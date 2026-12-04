"""StoreConfig loaders: cocostudio [[storage]] TOML, s3cmd config, environment."""

import pytest

from ichthyoflow.stores.config import StoreConfig

STORAGE_TOML = """
[[labelstudio]]
host = "https://ls.example"
token = "t"

[[storage]]
type = "s3"
bucket = "paleofishes"
endpoint_url = "https://vast.example"
aws_access_key_id = "AK"
aws_secret_access_key = "SK"
"""


def test_from_storage_toml_reads_cocostudio_shape(tmp_path):
    p = tmp_path / "ls_auth.toml"
    p.write_text(STORAGE_TOML)
    cfg = StoreConfig.from_storage_toml(p, root_prefix="ichthyolith_imagery")
    assert (cfg.bucket, cfg.root_prefix, cfg.endpoint_url) == ("paleofishes", "ichthyolith_imagery/", "https://vast.example")
    assert cfg.access_key.get_secret_value() == "AK"
    assert "SK" not in repr(cfg)  # secrets never print


def test_https_suppress_rewrites_endpoint(tmp_path):
    p = tmp_path / "a.toml"
    p.write_text(STORAGE_TOML)
    assert StoreConfig.from_storage_toml(p, https_suppress=True).endpoint_url == "http://vast.example"


def test_bucket_prefix_is_not_a_root_prefix(tmp_path):
    p = tmp_path / "a.toml"
    p.write_text(STORAGE_TOML.replace('type = "s3"', 'type = "s3"\nbucket_prefix = "ichthyolith_imagery/fullframe_labelstudio"'))
    assert StoreConfig.from_storage_toml(p).root_prefix == ""


def test_storage_toml_needs_one_matching_entry(tmp_path):
    second = STORAGE_TOML.split("[[storage]]")[1].replace('"paleofishes"', '"other"')
    p = tmp_path / "a.toml"
    p.write_text(STORAGE_TOML + "\n[[storage]]" + second)
    with pytest.raises(ValueError, match="exactly one"):
        StoreConfig.from_storage_toml(p)
    assert StoreConfig.from_storage_toml(p, bucket="other").bucket == "other"


def test_from_s3cfg(tmp_path):
    p = tmp_path / "x.s3cfg"
    p.write_text("[default]\nhost_base = vast.example\nuse_https = False\naccess_key = AK\nsecret_key = SK\n")
    cfg = StoreConfig.from_s3cfg(p, bucket="paleofishes", root_prefix="ichthyolith_imagery/")
    assert cfg.endpoint_url == "http://vast.example" and cfg.root_prefix == "ichthyolith_imagery/"


def test_from_env():
    cfg = StoreConfig.from_env({"ICHTHYOFLOW_S3_BUCKET": "dev", "ICHTHYOFLOW_S3_ENDPOINT": "http://127.0.0.1:9000",
                                "ICHTHYOFLOW_S3_ROOT_PREFIX": "ichthyolith_imagery"})
    assert (cfg.bucket, cfg.endpoint_url, cfg.root_prefix, cfg.addressing_style) == (
        "dev", "http://127.0.0.1:9000", "ichthyolith_imagery/", "path"
    )
    virtual = StoreConfig.from_env({"ICHTHYOFLOW_S3_BUCKET": "dev", "ICHTHYOFLOW_S3_PATH_STYLE": "false"})
    assert virtual.addressing_style == "virtual"


def test_store_builder_carries_prefix():
    cfg = StoreConfig(bucket="b", root_prefix="ichthyolith_imagery/")
    store = cfg.store(client=object())
    assert store.full_key("roi_chips/x.png") == "ichthyolith_imagery/roi_chips/x.png"
