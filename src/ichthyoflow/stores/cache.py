"""Verified atomic filesystem cache and ``CachingStore`` wrapper for model files.

Implements ``deploy-flows-and-workers`` tasks 2.2 and 2.3 (spec ``model-file-cache``):
- :class:`VerifiedFilesystemCache` subclasses amplify's
  :class:`storage.fs.FilesystemStore` to write atomically via a temp file +
  ``os.replace``, verify SHA-256 against expected digests, and expose
  :meth:`path`.
- :class:`ModelCache` wires amplify's :class:`storage.utils.CachingStore` over
  ``main_store`` (S3 :class:`~ichthyoflow.stores.s3.ObjectStore` or any
  :class:`storage.object.ObjectStore`) and :class:`VerifiedFilesystemCache`
  rooted at ``ICHTHYOFLOW_CACHE_DIR``, mirroring the bucket's key layout
  (``models/x.pt`` -> ``$ICHTHYOFLOW_CACHE_DIR/models/x.pt``).
"""

from __future__ import annotations

import hashlib
import logging
import os
import tempfile
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Any

from storage.fs import FilesystemStore
from storage.object import ObjectStore as AmplifyObjectStore
from storage.utils import CachingStore

from ichthyoflow.schemas.catalogue import ModelRef
from ichthyoflow.stores.s3 import sha256_file

logger = logging.getLogger(__name__)


class CacheIntegrityError(ValueError):
    """Raised when downloaded or cached bytes do not match the expected SHA-256."""


def _validate_cache_key(key: str) -> PurePosixPath:
    if not key or key != key.strip() or key.startswith("/"):
        raise ValueError(f"cache key must be a non-empty relative path, got {key!r}")
    parts = key.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"cache key must not contain empty or traversal segments: {key!r}")
    return PurePosixPath(*parts)


def _normalize_prefix(prefix: str) -> str:
    clean = prefix.strip("/")
    return f"{clean}/" if clean else ""


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class VerifiedFilesystemCache(FilesystemStore):
    """Atomic, SHA-256-verifying subclass of amplify's :class:`FilesystemStore`.

    Writes always go to a unique hidden temporary file in the destination
    directory, are optionally verified against an expected SHA-256 digest, are
    flushed/fsynced, and are moved into place via :func:`os.replace` so neither
    crashes nor concurrent worker processes can ever observe a partial file.
    """

    def __init__(self, root_path: str | os.PathLike[str]) -> None:
        self._root = Path(root_path).resolve()
        super().__init__(str(self._root))
        self._local = threading.local()

    def path(self, key: str) -> Path:
        """Return the local filesystem :class:`Path` for ``key`` inside the cache."""
        rel = _validate_cache_key(key)
        resolved = (self._root / rel).resolve()
        if not resolved.is_relative_to(self._root):
            raise ValueError(f"cache key escapes cache root: {key!r}")
        return resolved

    def _path(self, key: str) -> str:
        return str(self.path(key))

    @contextmanager
    def _expect_sha256(self, key: str, expected_sha256: str) -> Iterator[None]:
        expected_map: dict[str, str] = getattr(self._local, "expected", None) or {}
        self._local.expected = expected_map
        prev = expected_map.get(key)
        expected_map[key] = expected_sha256.lower()
        try:
            yield
        finally:
            if prev is None:
                expected_map.pop(key, None)
            else:
                expected_map[key] = prev

    def _expected_for(self, key: str) -> str | None:
        expected_map: dict[str, str] | None = getattr(self._local, "expected", None)
        return None if not expected_map else expected_map.get(key)

    def verify(self, key: str, expected_sha256: str) -> bool:
        """Return True iff ``key`` exists in cache and its SHA-256 matches ``expected_sha256``."""
        dest = self.path(key)
        if not dest.is_file():
            return False
        try:
            actual = sha256_file(dest)
        except FileNotFoundError:
            return False
        return actual == expected_sha256.lower()

    def put(self, key: str, data: bytes) -> None:
        """Atomically write ``data`` to ``key`` via a temporary file and rename."""
        body = data.read() if hasattr(data, "read") else bytes(data)
        expected = self._expected_for(key)
        self.put_verified(key, body, expected_sha256=expected)

    def put_verified(
        self,
        key: str,
        data: bytes,
        *,
        expected_sha256: str | None = None,
    ) -> Path:
        """Atomically write ``data`` to ``key``, verifying SHA-256 before rename if given."""
        if expected_sha256 is not None:
            actual = _sha256_bytes(data)
            want = expected_sha256.lower()
            if actual != want:
                raise CacheIntegrityError(
                    f"{key}: downloaded bytes SHA-256 mismatch (expected {want}, got {actual})"
                )

        dest = self.path(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=dest.parent,
                prefix=f".{dest.name}.",
                suffix=".tmp",
                delete=False,
            ) as tmp:
                tmp_path = Path(tmp.name)
                tmp.write(data)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp_path, dest)
            tmp_path = None
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
        return dest

    def put_from_downloader(
        self,
        key: str,
        download_fn: Callable[[Path], Any],
        *,
        expected_sha256: str | None = None,
    ) -> Path:
        """Stream a download into a temp file in the cache dir, verify SHA-256, then rename."""
        dest = self.path(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=dest.parent,
            prefix=f".{dest.name}.",
            suffix=".tmp",
        )
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            download_fn(tmp_path)
            if expected_sha256 is not None:
                actual = sha256_file(tmp_path)
                want = expected_sha256.lower()
                if actual != want:
                    raise CacheIntegrityError(
                        f"{key}: downloaded file SHA-256 mismatch (expected {want}, got {actual})"
                    )
            os.replace(tmp_path, dest)
            tmp_path = None
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
        return dest

    def keys(self, prefix: str = "") -> Iterator[str]:
        """Yield cached relative POSIX keys matching ``prefix``, ignoring hidden temp files."""
        if not self._root.exists():
            return
        for dirpath, _dirnames, filenames in os.walk(self._root):
            for filename in filenames:
                if filename.startswith(".") and filename.endswith(".tmp"):
                    continue
                rel = Path(dirpath, filename).relative_to(self._root).as_posix()
                if not prefix or rel.startswith(prefix):
                    yield rel


class ModelCache:
    """Read-through model cache backed by amplify's :class:`CachingStore`.

    Models live in ``main_store`` under ``models_prefix`` (default ``models/``)
    and are cached on disk under ``cache_dir`` preserving the bucket's key
    layout: ``models/sam2.1_hiera_large.pt`` ->
    ``<cache_dir>/models/sam2.1_hiera_large.pt``.
    """

    def __init__(
        self,
        main_store: AmplifyObjectStore,
        cache_dir: str | os.PathLike[str],
        *,
        models_prefix: str = "models/",
    ) -> None:
        self.main_store = main_store
        self.cache_store = VerifiedFilesystemCache(cache_dir)
        self.caching_store = CachingStore(main_store, self.cache_store)
        self.models_prefix = _normalize_prefix(models_prefix)

    def model_key(self, model_ref: ModelRef) -> str:
        """Bucket key for ``model_ref`` (e.g. ``models/sam2.1_hiera_large.pt``)."""
        name = model_ref.name
        if "/" in name or "\\" in name or name in (".", ".."):
            raise ValueError(
                f"model_ref.name must be a single file name, not a path or directory: {name!r}"
            )
        return f"{self.models_prefix}{name}"

    def cached_path(self, model_ref: ModelRef) -> Path:
        """Expected local cache path for ``model_ref`` (whether or not yet fetched)."""
        return self.cache_store.path(self.model_key(model_ref))

    def fetch(self, model_ref: ModelRef) -> Path:
        """Return a SHA-256-verified local path for ``model_ref``, downloading on miss or corruption."""
        key = self.model_key(model_ref)
        want = model_ref.sha256.lower()

        if self.cache_store.verify(key, want):
            return self.cache_store.path(key)

        if self.cache_store.exists(key):
            logger.warning(
                "model cache entry %s failed SHA-256 verification; discarding and re-downloading",
                key,
            )
            try:
                self.cache_store.delete(key)
            except KeyError:
                pass

        # Stream large checkpoints straight to a temp file when the main store supports it
        # (avoids holding ~900 MB checkpoint bytes in RAM); otherwise use CachingStore.get.
        get_file = getattr(self.main_store, "get_file", None)
        if callable(get_file):
            return self.cache_store.put_from_downloader(
                key,
                lambda tmp: get_file(key, tmp, verify=False),
                expected_sha256=want,
            )

        with self.cache_store._expect_sha256(key, want):
            self.caching_store.get(key)
        dest = self.cache_store.path(key)
        if not self.cache_store.verify(key, want):
            try:
                self.cache_store.delete(key)
            except KeyError:
                pass
            raise CacheIntegrityError(
                f"{key}: cached file failed SHA-256 verification after fetch (expected {want})"
            )
        return dest
