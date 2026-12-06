"""Tests for amplify ObjectStore compliance, VerifiedFilesystemCache, and ModelCache (tasks 2.1-2.3)."""

from __future__ import annotations

import concurrent.futures
import hashlib
import sys
from pathlib import Path
from unittest.mock import patch

import boto3
import pytest
from moto import mock_aws
from storage.fs import FilesystemStore
from storage.object import DictStore
from storage.object import ObjectStore as AmplifyObjectStore
from storage.utils import CachingStore

from ichthyoflow.schemas.catalogue import ModelRef
from ichthyoflow.stores.cache import CacheIntegrityError, ModelCache, VerifiedFilesystemCache
from ichthyoflow.stores.s3 import ImmutableKeyConflict, ObjectStore


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- Task 2.1: S3 ObjectStore satisfies amplify storage.object.ObjectStore ----


def test_s3_store_implements_amplify_object_store_without_storage_s3():
    assert issubclass(ObjectStore, AmplifyObjectStore)
    assert "storage.s3" not in sys.modules

    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket="paleofishes")
        store = ObjectStore(client, "paleofishes")

        store.put("models/demo.pt", b"weights-v1")
        assert store.exists("models/demo.pt")
        assert store.get("models/demo.pt") == b"weights-v1"
        assert list(store.keys(prefix="models/")) == ["models/demo.pt"]

        # put delegates to put_immutable (same bytes ok, different bytes conflict)
        store.put("models/demo.pt", b"weights-v1")
        with pytest.raises(ImmutableKeyConflict):
            store.put("models/demo.pt", b"weights-v2")

        store.delete("models/demo.pt")
        assert not store.exists("models/demo.pt")
        with pytest.raises(KeyError):
            store.get("models/demo.pt")

    assert "storage.s3" not in sys.modules


# --- Task 2.2: VerifiedFilesystemCache atomic write, SHA-256, path() ----------


def test_verified_cache_is_filesystem_store_with_path_and_atomic_write(tmp_path: Path):
    cache = VerifiedFilesystemCache(tmp_path / "cache")
    assert isinstance(cache, FilesystemStore)

    payload = b"checkpoint-bytes" * 64
    digest = _sha256(payload)
    key = "models/sam2.1_hiera_large.pt"

    dest = cache.put_verified(key, payload, expected_sha256=digest)
    assert dest == cache.path(key)
    assert dest == (tmp_path / "cache" / "models" / "sam2.1_hiera_large.pt").resolve()
    assert cache.verify(key, digest)
    assert cache.get(key) == payload
    assert list(cache.keys(prefix="models/")) == [key]
    # No stray .tmp files left in destination directory
    assert [p.name for p in dest.parent.iterdir()] == ["sam2.1_hiera_large.pt"]


def test_verified_cache_rejects_traversal_and_bad_sha(tmp_path: Path):
    cache = VerifiedFilesystemCache(tmp_path / "cache")
    with pytest.raises(ValueError, match="traversal"):
        cache.path("../outside.pt")
    with pytest.raises(ValueError, match="relative"):
        cache.path("/etc/passwd")

    with pytest.raises(CacheIntegrityError):
        cache.put_verified("models/bad.pt", b"actual", expected_sha256="0" * 64)
    assert not cache.exists("models/bad.pt")


# --- Task 2.3: CachingStore wiring, corruption recovery, concurrency ----------


def test_model_cache_downloads_once_and_recovers_from_corruption(tmp_path: Path):
    weights = b"sam2-checkpoint-payload-" * 1024
    ref = ModelRef(name="sam2.1_hiera_large.pt", sha256=_sha256(weights))

    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket="paleofishes")
        s3_store = ObjectStore(client, "paleofishes")
        s3_store.put_immutable("models/sam2.1_hiera_large.pt", weights)

        cache = ModelCache(s3_store, tmp_path / "cache", models_prefix="models/")
        assert isinstance(cache.caching_store, CachingStore)

        download_count = 0
        orig_get_file = s3_store.get_file

        def counting_get_file(*args, **kwargs):
            nonlocal download_count
            download_count += 1
            return orig_get_file(*args, **kwargs)

        with patch.object(s3_store, "get_file", side_effect=counting_get_file):
            # First fetch downloads from S3 into <cache>/models/sam2.1_hiera_large.pt
            path1 = cache.fetch(ref)
            assert path1 == (tmp_path / "cache" / "models" / "sam2.1_hiera_large.pt").resolve()
            assert path1.read_bytes() == weights
            assert download_count == 1

            # Second fetch uses the cached file without touching S3
            path2 = cache.fetch(ref)
            assert path2 == path1
            assert download_count == 1

            # Corrupt the cached file -> must discard and re-download
            path1.write_bytes(b"corrupted-partial-bytes")
            path3 = cache.fetch(ref)
            assert path3 == path1
            assert path3.read_bytes() == weights
            assert download_count == 2


def test_model_cache_with_generic_dict_store_and_bad_remote(tmp_path: Path):
    good = b"model-ok"
    ref = ModelRef(name="tiny.pt", sha256=_sha256(good))
    remote = DictStore({"models/tiny.pt": good})
    cache = ModelCache(remote, tmp_path / "cache")

    p = cache.fetch(ref)
    assert p.read_bytes() == good

    # Bad remote content must fail without leaving a file in cache
    bad_ref = ModelRef(name="tampered.pt", sha256="a" * 64)
    remote.put("models/tampered.pt", b"wrong-bytes")
    with pytest.raises(CacheIntegrityError):
        cache.fetch(bad_ref)
    assert not cache.cache_store.exists("models/tampered.pt")


def test_model_cache_concurrent_fetches_never_expose_partial_file(tmp_path: Path):
    payload = bytes(range(256)) * 4096  # 1 MiB
    digest = _sha256(payload)
    ref = ModelRef(name="concurrent.pt", sha256=digest)

    class SlowDictStore(DictStore):
        def get(self, key: str) -> bytes:
            return super().get(key)

    remote = SlowDictStore({"models/concurrent.pt": payload})
    cache = ModelCache(remote, tmp_path / "cache")

    def worker(_i: int) -> tuple[Path, str]:
        p = cache.fetch(ref)
        return p, _sha256(p.read_bytes())

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(worker, range(8)))

    expected_path = (tmp_path / "cache" / "models" / "concurrent.pt").resolve()
    for path, actual_sha in results:
        assert path == expected_path
        assert actual_sha == digest
    assert [p.name for p in expected_path.parent.iterdir()] == ["concurrent.pt"]
