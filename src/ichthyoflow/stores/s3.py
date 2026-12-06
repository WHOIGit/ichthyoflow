"""S3 object store adapter for image data (never catalogue tables).

Write rules (design.md risk "S3 target may not honour conditional writes"):
never rely on `If-None-Match`. Immutable keys are checked with a HEAD and a
comparison of `x-amz-meta-sha256` before the PUT. Two writers racing on one
content- or recipe-addressed key write identical bytes, so a lost race is
harmless; a HEAD that finds *different* content is a conflict and nothing is
overwritten.

Keys passed to and returned by this class are *logical* keys from
`ichthyoflow.core.keys` (`fullframe_fullres/{site}/{ffid}.png`). The store maps
them under `root_prefix` (e.g. `ichthyolith_imagery/` in VAST bucket
`paleofishes`), so catalogue records stay portable between RustFS and VAST.

Large files (fullframes, heightmaps) go through the `*_file` methods, which
hash in chunks and stream multipart uploads/downloads instead of holding
the object in memory.
"""

from __future__ import annotations

import enum
import hashlib
import os
import tempfile
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from botocore.exceptions import ClientError
from storage.object import ObjectStore as AmplifyObjectStore

SHA256_META = "sha256"  # stored as x-amz-meta-sha256
_CHUNK = 8 * 1024 * 1024


class ImmutableKeyConflict(RuntimeError):
    """An immutable key already holds different (or unverifiable) content."""


class PutOutcome(enum.Enum):
    WRITTEN = "written"
    ALREADY_PRESENT = "already_present"


@dataclass(frozen=True)
class PutResult:
    bucket: str
    key: str
    """Logical key (without root_prefix)."""
    sha256: str
    outcome: PutOutcome


def _sha256(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def sha256_file(path: str | os.PathLike) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


class ObjectStore(AmplifyObjectStore):
    """Thin wrapper over a boto3 S3 client and one bucket.

    Implements ``amplify-storage-utils``' :class:`storage.object.ObjectStore`
    (``get``, ``put`` -> :meth:`put_immutable`, ``exists``, ``delete``,
    ``keys(prefix=...)``) without importing ``storage.s3``.
    """

    def __init__(self, client: Any, bucket: str, *, root_prefix: str = "") -> None:
        if root_prefix and (root_prefix.startswith("/") or not root_prefix.endswith("/")):
            raise ValueError("root_prefix must be empty or relative and end with '/'")
        self.client = client
        self.bucket = bucket
        self.root_prefix = root_prefix

    def full_key(self, key: str) -> str:
        """The bucket key for a logical key."""
        if key.startswith("/"):
            raise ValueError(f"logical key must be relative: {key!r}")
        return self.root_prefix + key

    # --- reads -----------------------------------------------------------------

    def head_metadata(self, key: str) -> dict[str, str] | None:
        """User metadata of `key` (without the x-amz-meta- prefix), or None if absent."""
        try:
            response = self.client.head_object(Bucket=self.bucket, Key=self.full_key(key))
        except ClientError as error:
            if error.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
                return None
            raise
        return dict(response.get("Metadata", {}))

    def head_sha256(self, key: str) -> str | None:
        meta = self.head_metadata(key)
        return None if meta is None else meta.get(SHA256_META)

    def get(self, key: str) -> bytes:
        try:
            return self.client.get_object(Bucket=self.bucket, Key=self.full_key(key))["Body"].read()
        except ClientError as error:
            if error.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
                raise KeyError(key) from error
            raise

    def get_file(self, key: str, path: str | os.PathLike, *, verify: bool = True) -> Path:
        """Stream `key` to `path` (multipart download); optionally check x-amz-meta-sha256."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.client.download_file(self.bucket, self.full_key(key), str(path))
        if verify:
            expected = self.head_sha256(key)
            if expected is None or sha256_file(path) != expected:
                raise ValueError(f"{key}: downloaded bytes do not match x-amz-meta-sha256")
        return path

    def get_verified(self, key: str) -> bytes:
        """Read `key` and check its bytes against its `x-amz-meta-sha256`."""
        response = self.client.get_object(Bucket=self.bucket, Key=self.full_key(key))
        body = response["Body"].read()
        expected = response.get("Metadata", {}).get(SHA256_META)
        if expected is None or _sha256(body) != expected:
            raise ValueError(f"{key}: bytes do not match x-amz-meta-sha256")
        return body

    def reusable(self, key: str, *, mask_sha256: str) -> bool:
        """True if `key` exists and was written for exactly this full `mask_sha256`.

        Staging mask keys carry only the 8-hex `mask_hash`; this is the check
        that stops a prefix collision from reusing another mask's products.
        """
        meta = self.head_metadata(key)
        return meta is not None and meta.get("mask-sha256") == mask_sha256

    # --- writes ------------------------------------------------------------------

    def put(self, key: str, data: bytes) -> PutResult:
        """Implement :meth:`storage.object.ObjectStore.put` via :meth:`put_immutable`."""
        body = data.read() if hasattr(data, "read") else bytes(data)
        return self.put_immutable(key, body)

    def put_immutable(
        self,
        key: str,
        body: bytes,
        *,
        content_type: str | None = None,
        metadata: Mapping[str, str] | None = None,
    ) -> PutResult:
        """Write `body` to a key that must never change (staging, frozen exports).

        Already holding the same bytes (and metadata) is success; holding anything
        else, or an object with no sha256 metadata, raises ImmutableKeyConflict.
        """
        digest = _sha256(body)
        wanted = {**(metadata or {}), SHA256_META: digest}
        if self._already_present(key, wanted):
            return PutResult(self.bucket, key, digest, PutOutcome.ALREADY_PRESENT)
        self._put(key, body, wanted, content_type)
        return PutResult(self.bucket, key, digest, PutOutcome.WRITTEN)

    def put_immutable_file(
        self,
        key: str,
        path: str | os.PathLike,
        *,
        content_type: str | None = None,
        metadata: Mapping[str, str] | None = None,
    ) -> PutResult:
        """`put_immutable` for a large local file: chunked hash, streamed multipart upload."""
        digest = sha256_file(path)
        wanted = {**(metadata or {}), SHA256_META: digest}
        if self._already_present(key, wanted):
            return PutResult(self.bucket, key, digest, PutOutcome.ALREADY_PRESENT)
        self._upload(key, path, wanted, content_type)
        return PutResult(self.bucket, key, digest, PutOutcome.WRITTEN)

    def put_replaceable(
        self,
        key: str,
        body: bytes,
        *,
        content_type: str | None = None,
        metadata: Mapping[str, str] | None = None,
    ) -> PutResult:
        """Write `body` to a key whose content may change (canonical products).

        The caller records the returned sha256 in a catalogue record
        (`canonical_publication`), which is what tracks the change.
        """
        digest = _sha256(body)
        self._put(key, body, {**(metadata or {}), SHA256_META: digest}, content_type)
        return PutResult(self.bucket, key, digest, PutOutcome.WRITTEN)

    def put_replaceable_file(
        self,
        key: str,
        path: str | os.PathLike,
        *,
        content_type: str | None = None,
        metadata: Mapping[str, str] | None = None,
    ) -> PutResult:
        """`put_replaceable` for a large local file (e.g. a fullframe PNG)."""
        digest = sha256_file(path)
        self._upload(key, path, {**(metadata or {}), SHA256_META: digest}, content_type)
        return PutResult(self.bucket, key, digest, PutOutcome.WRITTEN)

    def exists(self, key: str) -> bool:
        """Return True if ``key`` exists in the bucket."""
        return self.head_metadata(key) is not None

    def keys(self, prefix: str = "") -> Iterator[str]:
        """Yield logical keys beneath ``prefix``."""
        full_prefix = self.full_key(prefix) if prefix else self.root_prefix
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=full_prefix):
            for obj in page.get("Contents", []):
                raw_key = obj["Key"]
                if self.root_prefix and raw_key.startswith(self.root_prefix):
                    yield raw_key[len(self.root_prefix) :]
                else:
                    yield raw_key

    def list_keys(self, prefix: str = "") -> list[str]:
        """Return sorted logical keys beneath ``prefix``."""
        return sorted(self.keys(prefix))

    def delete(self, key: str) -> None:
        """Delete a single object at ``key``."""
        self.client.delete_object(Bucket=self.bucket, Key=self.full_key(key))

    def move_immutable(
        self,
        src_key: str,
        dst_key: str,
        *,
        dst_store: "ObjectStore | None" = None,
        content_type: str | None = None,
    ) -> PutResult:
        """Move ``src_key`` to ``dst_key`` without ever overwriting a conflicting destination.

        Streams ``src_key`` through a temporary file, writes ``dst_key`` via
        :meth:`put_immutable_file` (HEAD + ``x-amz-meta-sha256`` check), verifies
        the destination SHA-256 matches, and only then deletes ``src_key``.
        On conflict or failure, ``src_key`` is left untouched.
        """
        target = dst_store or self
        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp) / "object"
            self.get_file(src_key, local, verify=False)
            result = target.put_immutable_file(dst_key, local, content_type=content_type)
            dst_sha = target.head_sha256(dst_key)
            if dst_sha != result.sha256:
                raise RuntimeError(
                    f"destination {dst_key!r} SHA-256 verification failed after copy "
                    f"(expected {result.sha256}, got {dst_sha})"
                )
        self.delete(src_key)
        return result

    def delete_prefix(self, prefix: str) -> int:
        """Delete every object under `prefix` (staging purges); returns the count."""
        if not prefix.endswith("/"):
            raise ValueError("prefix must end with '/' so it cannot match sibling keys")
        deleted = 0
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=self.full_key(prefix)):
            objects = [{"Key": o["Key"]} for o in page.get("Contents", [])]
            if objects:
                self.client.delete_objects(Bucket=self.bucket, Delete={"Objects": objects, "Quiet": True})
                deleted += len(objects)
        return deleted

    def _already_present(self, key: str, wanted: Mapping[str, str]) -> bool:
        """True if `key` holds exactly `wanted` metadata; raise if it holds anything else."""
        existing = self.head_metadata(key)
        if existing is None:
            return False
        if SHA256_META not in existing:
            raise ImmutableKeyConflict(f"{key}: exists with no sha256 metadata; refusing to overwrite")
        if any(existing.get(k) != v for k, v in wanted.items()):
            raise ImmutableKeyConflict(f"{key}: exists with different content or metadata")
        return True

    def _put(self, key: str, body: bytes, metadata: Mapping[str, str], content_type: str | None) -> None:
        extra = {"ContentType": content_type} if content_type else {}
        self.client.put_object(
            Bucket=self.bucket, Key=self.full_key(key), Body=body, Metadata=dict(metadata), **extra
        )

    def _upload(
        self, key: str, path: str | os.PathLike, metadata: Mapping[str, str], content_type: str | None
    ) -> None:
        extra: dict[str, Any] = {"Metadata": dict(metadata)}
        if content_type:
            extra["ContentType"] = content_type
        self.client.upload_file(str(path), self.bucket, self.full_key(key), ExtraArgs=extra)
