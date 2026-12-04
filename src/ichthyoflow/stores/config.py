"""Where image data lives: one S3 endpoint, one bucket, one root prefix.

Credentials never live in the repo. Load them from:

- a TOML secrets file with cocostudio's `[[storage]]` shape (`type = "s3"`,
  `bucket`, `endpoint_url`, `aws_access_key_id`, `aws_secret_access_key`), so one
  file such as cocostudio's `ls_auth.toml` can serve both tools. The prefix comes
  from an optional `root_prefix` key or argument. cocostudio's `bucket_prefix` is
  deliberately ignored: it names one product's folder, not the imagery root;
- an s3cmd config (`~/s3cfg/*.s3cfg`: `host_base`, `use_https`, keys);
- environment variables (`ICHTHYOFLOW_S3_*`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`).

Keys produced by `ichthyoflow.core.keys` are storage-agnostic
(`fullframe_fullres/{site}/{ffid}.png`); `root_prefix` maps them into the bucket,
e.g. VAST bucket `paleofishes` + `ichthyolith_imagery/`.
"""

from __future__ import annotations

import configparser
import os
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

if TYPE_CHECKING:
    from .s3 import ObjectStore


class StoreConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    bucket: str = Field(min_length=1)
    root_prefix: str = ""
    """Prepended to every logical key; empty or ending in '/' (e.g. 'ichthyolith_imagery/')."""
    endpoint_url: str | None = None
    """Full URL with scheme, e.g. http://vast.whoi.edu or http://127.0.0.1:9000; None = AWS."""
    access_key: SecretStr | None = None
    secret_key: SecretStr | None = None
    region: str = "us-east-1"
    addressing_style: Literal["path", "virtual", "auto"] = "path"
    verify: bool | str = True
    """TLS verification: True, False, or a CA bundle path."""

    @field_validator("root_prefix")
    @classmethod
    def _prefix_shape(cls, value: str) -> str:
        if value and (value.startswith("/") or not value.endswith("/")):
            raise ValueError("root_prefix must be empty or relative and end with '/'")
        return value

    # --- loaders -----------------------------------------------------------------

    @classmethod
    def from_storage_toml(
        cls,
        path: str | os.PathLike,
        *,
        bucket: str | None = None,
        root_prefix: str | None = None,
        https_suppress: bool = False,
    ) -> "StoreConfig":
        """Read a cocostudio-style `[[storage]]` entry (the one matching `bucket`, or the only one).

        `https_suppress` rewrites an https endpoint to http. Label Studio needs
        https for VAST, while local boto3 only works over http to vast.whoi.edu
        (same switch as cocostudio's `s3_https_suppress`).
        """
        data = tomllib.loads(Path(path).expanduser().read_text())
        entries = [e for e in data.get("storage", []) if e.get("type", "s3") == "s3"]
        if bucket is not None:
            entries = [e for e in entries if e.get("bucket") == bucket]
        if len(entries) != 1:
            raise ValueError(f"{path}: expected exactly one [[storage]] s3 entry"
                             f"{f' for bucket {bucket!r}' if bucket else ''}, found {len(entries)}")
        entry = entries[0]
        endpoint = entry.get("endpoint_url") or None
        if https_suppress and endpoint and endpoint.startswith("https://"):
            endpoint = "http://" + endpoint.removeprefix("https://")
        prefix = root_prefix if root_prefix is not None else entry.get("root_prefix", "")
        return cls(
            bucket=entry["bucket"],
            root_prefix=_as_dir(prefix),
            endpoint_url=endpoint,
            access_key=entry.get("aws_access_key_id") or None,
            secret_key=entry.get("aws_secret_access_key") or None,
        )

    @classmethod
    def from_s3cfg(cls, path: str | os.PathLike, *, bucket: str, root_prefix: str = "") -> "StoreConfig":
        """Read an s3cmd config's `[default]` section (host_base, use_https, access/secret key)."""
        parser = configparser.ConfigParser()
        if not parser.read(Path(path).expanduser()):
            raise FileNotFoundError(path)
        cfg = parser["default"]
        scheme = "https" if cfg.get("use_https", "false").lower() == "true" else "http"
        return cls(
            bucket=bucket,
            root_prefix=_as_dir(root_prefix),
            endpoint_url=f"{scheme}://{cfg['host_base']}",
            access_key=cfg["access_key"],
            secret_key=cfg["secret_key"],
        )

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> "StoreConfig":
        """ICHTHYOFLOW_S3_BUCKET (required), ICHTHYOFLOW_S3_ROOT_PREFIX, ICHTHYOFLOW_S3_ENDPOINT,
        ICHTHYOFLOW_S3_PATH_STYLE (default true), AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_REGION."""
        env = os.environ if environ is None else environ
        path_style_raw = env.get("ICHTHYOFLOW_S3_PATH_STYLE", "true").strip().lower()
        if path_style_raw in ("true", "1", "yes", "path"):
            addressing: Literal["path", "virtual", "auto"] = "path"
        elif path_style_raw in ("false", "0", "no", "virtual"):
            addressing = "virtual"
        elif path_style_raw == "auto":
            addressing = "auto"
        else:
            raise ValueError(
                f"invalid ICHTHYOFLOW_S3_PATH_STYLE={path_style_raw!r}; expected true/false/auto"
            )
        return cls(
            bucket=env["ICHTHYOFLOW_S3_BUCKET"],
            root_prefix=_as_dir(env.get("ICHTHYOFLOW_S3_ROOT_PREFIX", "")),
            endpoint_url=env.get("ICHTHYOFLOW_S3_ENDPOINT") or None,
            access_key=env.get("AWS_ACCESS_KEY_ID") or None,
            secret_key=env.get("AWS_SECRET_ACCESS_KEY") or None,
            region=env.get("AWS_REGION", "us-east-1"),
            addressing_style=addressing,
        )

    # --- builders ----------------------------------------------------------------

    def client(self) -> Any:
        import boto3
        from botocore.config import Config

        return boto3.client(
            "s3",
            endpoint_url=self.endpoint_url,
            aws_access_key_id=self.access_key.get_secret_value() if self.access_key else None,
            aws_secret_access_key=self.secret_key.get_secret_value() if self.secret_key else None,
            region_name=self.region,
            verify=self.verify,
            config=Config(s3={"addressing_style": self.addressing_style}),
        )

    def store(self, client: Any | None = None) -> "ObjectStore":
        from .s3 import ObjectStore

        return ObjectStore(client or self.client(), self.bucket, root_prefix=self.root_prefix)


def _as_dir(prefix: str) -> str:
    """Normalize 'ichthyolith_imagery' / '/ichthyolith_imagery/' to 'ichthyolith_imagery/'."""
    prefix = prefix.strip("/")
    return f"{prefix}/" if prefix else ""
