"""Environment-driven runtime settings for ``ichthyoflow`` flows, workers, and registration.

Environment variables (``deploy-flows-and-workers/design.md``):

- ``PREFECT_API_URL``: Prefect server API URL (required for workers & registration)
- ``ICHTHYOFLOW_WORK_POOL``: work pool a worker polls (``cpu``, ``gpu-sati``, ``gpu-sam2plus``)
- ``ICHTHYOLITH_DB_URL``, ``ICHTHYOLITH_DB_TOKEN``: ``ichthyolith-db`` service URL and bearer token
- ``ICHTHYOFLOW_OPS_DB_URL``: SQLAlchemy URL for ``ichthyoflow``'s operational ledgers
- ``ICHTHYOFLOW_S3_ENDPOINT``, ``ICHTHYOFLOW_S3_BUCKET``, ``AWS_ACCESS_KEY_ID``, ``AWS_SECRET_ACCESS_KEY``
- ``ICHTHYOFLOW_S3_PATH_STYLE``: path-style addressing (default ``true``)
- ``ICHTHYOFLOW_S3_ROOT_PREFIX``: imagery prefix (default ``ichthyolith_imagery/``)
- ``ICHTHYOFLOW_S3_MODELS_PREFIX``: model files prefix (default ``models/``)
- ``ICHTHYOFLOW_S3_INBOX_PREFIX``: raw fullframes awaiting ingest (default ``ichthyoflow_inbox/``)
- ``ICHTHYOFLOW_S3_INBOX_DONE_PREFIX``: ingested raw files and configs (default ``ichthyoflow_inbox_done/``)
- ``ICHTHYOFLOW_CACHE_DIR``: local cache directory (required for GPU workers)

Provision the operational SQL tables once:

    python -m ichthyoflow.settings provision
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from ichthyolith_db.client import IchthyolithImprovClient

from ichthyoflow.stores.config import StoreConfig, _as_dir
from ichthyoflow.stores.registry import OpsLedger
from ichthyoflow.stores.s3 import ObjectStore

# Optional test-only factory hook so in-process FastAPI TestClient suites can run
# Prefect flows without binding a TCP port.
_TEST_CATALOGUE_CLIENT_FACTORY: Callable[[], IchthyolithImprovClient] | None = None


@contextmanager
def override_catalogue_client(
    factory: Callable[[], IchthyolithImprovClient],
) -> Iterator[None]:
    """Context manager for tests to supply an in-process ``IchthyolithImprovClient``."""
    global _TEST_CATALOGUE_CLIENT_FACTORY
    previous = _TEST_CATALOGUE_CLIENT_FACTORY
    _TEST_CATALOGUE_CLIENT_FACTORY = factory
    try:
        yield
    finally:
        _TEST_CATALOGUE_CLIENT_FACTORY = previous


@dataclass(frozen=True)
class Settings:
    catalogue_url: str | None
    catalogue_token: str | None
    ops_db_url: str
    s3_bucket: str
    s3_endpoint: str | None = None
    s3_path_style: bool = True
    s3_root_prefix: str = "ichthyolith_imagery/"
    s3_models_prefix: str = "models/"
    s3_inbox_prefix: str = "ichthyoflow_inbox/"
    s3_inbox_done_prefix: str = "ichthyoflow_inbox_done/"
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None
    aws_region: str = "us-east-1"
    cache_dir: Path | None = None
    work_pool: str | None = None
    prefect_api_url: str | None = None

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if environ is None else environ

        ops_db_url = env.get("ICHTHYOFLOW_OPS_DB_URL")
        if not ops_db_url:
            raise ValueError("ICHTHYOFLOW_OPS_DB_URL is required")

        bucket = env.get("ICHTHYOFLOW_S3_BUCKET")
        if not bucket:
            raise ValueError("ICHTHYOFLOW_S3_BUCKET is required")

        path_style_raw = env.get("ICHTHYOFLOW_S3_PATH_STYLE", "true").strip().lower()
        if path_style_raw in ("true", "1", "yes", "path"):
            path_style = True
        elif path_style_raw in ("false", "0", "no", "virtual"):
            path_style = False
        else:
            raise ValueError(
                f"invalid ICHTHYOFLOW_S3_PATH_STYLE={path_style_raw!r}; expected true or false"
            )

        cache_raw = env.get("ICHTHYOFLOW_CACHE_DIR")
        cache_dir = Path(cache_raw).expanduser().resolve() if cache_raw else None

        return cls(
            catalogue_url=env.get("ICHTHYOLITH_DB_URL") or None,
            catalogue_token=env.get("ICHTHYOLITH_DB_TOKEN") or None,
            ops_db_url=ops_db_url,
            s3_bucket=bucket,
            s3_endpoint=env.get("ICHTHYOFLOW_S3_ENDPOINT") or None,
            s3_path_style=path_style,
            s3_root_prefix=_as_dir(env.get("ICHTHYOFLOW_S3_ROOT_PREFIX", "ichthyolith_imagery/")),
            s3_models_prefix=_as_dir(env.get("ICHTHYOFLOW_S3_MODELS_PREFIX", "models/")),
            s3_inbox_prefix=_as_dir(env.get("ICHTHYOFLOW_S3_INBOX_PREFIX", "ichthyoflow_inbox/")),
            s3_inbox_done_prefix=_as_dir(
                env.get("ICHTHYOFLOW_S3_INBOX_DONE_PREFIX", "ichthyoflow_inbox_done/")
            ),
            aws_access_key_id=env.get("AWS_ACCESS_KEY_ID") or None,
            aws_secret_access_key=env.get("AWS_SECRET_ACCESS_KEY") or None,
            aws_region=env.get("AWS_REGION", "us-east-1"),
            cache_dir=cache_dir,
            work_pool=env.get("ICHTHYOFLOW_WORK_POOL") or None,
            prefect_api_url=env.get("PREFECT_API_URL") or None,
        )

    def store_config(self, *, root_prefix: str | None = None) -> StoreConfig:
        prefix = self.s3_root_prefix if root_prefix is None else _as_dir(root_prefix)
        return StoreConfig(
            bucket=self.s3_bucket,
            root_prefix=prefix,
            endpoint_url=self.s3_endpoint,
            access_key=self.aws_access_key_id,
            secret_key=self.aws_secret_access_key,
            region=self.aws_region,
            addressing_style="path" if self.s3_path_style else "virtual",
        )

    def store(self) -> ObjectStore:
        """Imagery object store rooted at ``ICHTHYOFLOW_S3_ROOT_PREFIX``."""
        return self.store_config(root_prefix=self.s3_root_prefix).store()

    def bucket_store(self) -> ObjectStore:
        """Bucket-root object store (no root prefix), for inbox, inbox_done, and models."""
        return self.store_config(root_prefix="").store()

    def model_cache(self) -> "ModelCache":
        """Verified local cache for model files under ``ICHTHYOFLOW_S3_MODELS_PREFIX``."""
        from ichthyoflow.stores.cache import ModelCache

        if self.cache_dir is None:
            raise ValueError(
                "ICHTHYOFLOW_CACHE_DIR is required to load models through the model cache"
            )
        return ModelCache(
            self.bucket_store(),
            self.cache_dir,
            models_prefix=self.s3_models_prefix,
        )

    def ops_ledger(self, *, ensure_tables: bool = True) -> OpsLedger:
        """Operational SQL ledger for operations and Label Studio review tracking."""
        ledger = OpsLedger(self.ops_db_url)
        if ensure_tables:
            ledger.create_tables()
        return ledger

    def catalogue_client(self) -> IchthyolithImprovClient:
        """HTTP client for the ``ichthyolith-db`` catalogue service."""
        if _TEST_CATALOGUE_CLIENT_FACTORY is not None:
            return _TEST_CATALOGUE_CLIENT_FACTORY()
        return IchthyolithImprovClient(
            base_url=self.catalogue_url,
            token=self.catalogue_token,
        )

    def provision(self) -> OpsLedger:
        """Create the operational ledger tables if they do not exist."""
        return self.ops_ledger(ensure_tables=True)


if __name__ == "__main__":
    if sys.argv[1:] != ["provision"]:
        sys.exit("usage: python -m ichthyoflow.settings provision")
    settings = Settings.from_env()
    settings.provision()
    print(f"provisioned operational ledger at {settings.ops_db_url}")
