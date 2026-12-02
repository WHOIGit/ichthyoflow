"""Where a local ichthyoflow installation keeps its state.

    ICHTHYOFLOW_DATA_DIR      default ./data       catalogue (columnar/ + oltp.sqlite)
    ICHTHYOFLOW_STORAGE_TOML  default {data}/rustfs/storage.toml   S3 config (see stores.config)

Prefect tasks receive plain values, not open clients or database handles
(those can't be serialized or shared across task runs), so each task builds
what it needs from `Settings.from_env()`.

Create the tables once, from one process, before running flows:

    python -m ichthyoflow.settings provision
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from ichthyoflow.stores.catalogue import Catalogue
from ichthyoflow.stores.config import StoreConfig
from ichthyoflow.stores.registry import Registry
from ichthyoflow.stores.s3 import ObjectStore


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    storage_toml: Path

    @classmethod
    def from_env(cls) -> "Settings":
        data = Path(os.environ.get("ICHTHYOFLOW_DATA_DIR", "data")).resolve()
        toml = Path(os.environ.get("ICHTHYOFLOW_STORAGE_TOML", data / "rustfs" / "storage.toml")).resolve()
        return cls(data_dir=data, storage_toml=toml)

    @property
    def columnar_root(self) -> Path:
        return self.data_dir / "catalogue" / "columnar"

    @property
    def sqlite_path(self) -> Path:
        return self.data_dir / "catalogue" / "oltp.sqlite"

    def store_config(self) -> StoreConfig:
        return StoreConfig.from_storage_toml(self.storage_toml)

    def store(self) -> ObjectStore:
        return self.store_config().store()

    def registry(self) -> Registry:
        return Registry.sqlite(self.sqlite_path)

    def catalogue(self) -> Catalogue:
        return Catalogue.open(self.columnar_root, self.registry())

    def provision(self) -> Catalogue:
        return Catalogue.provision(self.columnar_root, self.registry())


if __name__ == "__main__":
    if sys.argv[1:] != ["provision"]:
        sys.exit("usage: python -m ichthyoflow.settings provision")
    settings = Settings.from_env()
    settings.provision()
    print(f"provisioned catalogue in {settings.data_dir / 'catalogue'}")
