"""S3 object store adapter (spec: no reliance on If-None-Match; HEAD + compare
x-amz-meta-sha256; full-checksum collision detection for mask-hash keys)."""

import hashlib

import boto3
import pytest
from moto import mock_aws

from ichthyoflow.stores.s3 import ImmutableKeyConflict, ObjectStore, PutOutcome

BUCKET = "ichthyolith-imagery"
KEY = "roi_staging/v1/TN449-3GC/F/roi00001/265603c027d50508/chip.png"


@pytest.fixture
def store():
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket=BUCKET)
        yield ObjectStore(client, BUCKET)


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


# --- immutable keys (staging, content-addressed) ------------------------------------

def test_put_immutable_writes_bytes_and_sha256_metadata(store):
    ref = store.put_immutable(KEY, b"png-bytes", content_type="image/png")
    assert ref.outcome is PutOutcome.WRITTEN
    assert ref.sha256 == sha(b"png-bytes")
    assert store.get(KEY) == b"png-bytes"
    assert store.head_sha256(KEY) == sha(b"png-bytes")


def test_put_immutable_same_bytes_again_is_a_no_op(store):
    store.put_immutable(KEY, b"png-bytes")
    ref = store.put_immutable(KEY, b"png-bytes")
    assert ref.outcome is PutOutcome.ALREADY_PRESENT


def test_put_immutable_refuses_different_bytes(store):
    store.put_immutable(KEY, b"png-bytes")
    with pytest.raises(ImmutableKeyConflict):
        store.put_immutable(KEY, b"other-bytes")
    assert store.get(KEY) == b"png-bytes"


def test_object_without_sha256_metadata_is_treated_as_a_conflict(store):
    # written by something else: we cannot prove it holds our bytes, so never overwrite
    store.client.put_object(Bucket=BUCKET, Key=KEY, Body=b"png-bytes")
    with pytest.raises(ImmutableKeyConflict, match="no sha256"):
        store.put_immutable(KEY, b"png-bytes")


def test_mask_hash_prefix_collision_is_detected(store):
    # two different masks share the 8-hex mask_hash, so the same staging key
    mask_key = KEY.replace("chip.png", "mask-a1b2c3d4/mask.png")
    sha_a, sha_b = "a1b2c3d4" + "0" * 56, "a1b2c3d4" + "f" * 56
    store.put_immutable(mask_key, b"mask-a", metadata={"mask-sha256": sha_a})
    with pytest.raises(ImmutableKeyConflict):
        store.put_immutable(mask_key, b"mask-b", metadata={"mask-sha256": sha_b})


def test_reader_verifies_full_mask_sha256_before_reuse(store):
    mask_key = KEY.replace("chip.png", "mask-a1b2c3d4/mask.png")
    sha_a, sha_b = "a1b2c3d4" + "0" * 56, "a1b2c3d4" + "f" * 56
    store.put_immutable(mask_key, b"mask-a", metadata={"mask-sha256": sha_a})
    assert store.head_metadata(mask_key)["mask-sha256"] == sha_a
    assert store.reusable(mask_key, mask_sha256=sha_a)
    assert not store.reusable(mask_key, mask_sha256=sha_b)
    assert not store.reusable(KEY + ".missing", mask_sha256=sha_a)


def test_get_verified_detects_corruption(store):
    store.put_immutable(KEY, b"png-bytes")
    store.client.put_object(Bucket=BUCKET, Key=KEY, Body=b"tampered", Metadata={"sha256": sha(b"png-bytes")})
    with pytest.raises(ValueError, match="sha256"):
        store.get_verified(KEY)


# --- replaceable keys (canonical products) --------------------------------------------

def test_put_replaceable_overwrites_and_returns_new_checksum(store):
    canon = "roi_chips/TN449-3GC/S/F__roi00001.chip.png"
    first = store.put_replaceable(canon, b"v1")
    second = store.put_replaceable(canon, b"v2")
    assert (first.sha256, second.sha256) == (sha(b"v1"), sha(b"v2"))
    assert store.get(canon) == b"v2" and store.head_sha256(canon) == sha(b"v2")


# --- misc -------------------------------------------------------------------------------

def test_head_of_missing_key_is_none(store):
    assert store.head_sha256("nope") is None
    assert store.head_metadata("nope") is None


def test_delete_prefix_removes_only_that_prefix(store):
    for k in ["roi_staging/v1/S/F/a", "roi_staging/v1/S/F/b", "roi_staging/v1/S/G/a"]:
        store.put_immutable(k, k.encode())
    assert store.delete_prefix("roi_staging/v1/S/F/") == 2
    assert store.head_sha256("roi_staging/v1/S/G/a") is not None
    assert store.head_sha256("roi_staging/v1/S/F/a") is None


# --- root prefix ------------------------------------------------------------------------

@pytest.fixture
def prefixed():
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket="paleofishes")
        yield ObjectStore(client, "paleofishes", root_prefix="ichthyolith_imagery/")


def test_logical_keys_land_under_root_prefix(prefixed):
    ref = prefixed.put_immutable("fullframe_fullres/S/F.png", b"x")
    assert ref.key == "fullframe_fullres/S/F.png"  # records keep the portable logical key
    raw = prefixed.client.list_objects_v2(Bucket="paleofishes")["Contents"]
    assert [o["Key"] for o in raw] == ["ichthyolith_imagery/fullframe_fullres/S/F.png"]
    assert prefixed.get("fullframe_fullres/S/F.png") == b"x"
    assert prefixed.head_sha256("fullframe_fullres/S/F.png") == sha(b"x")


def test_delete_prefix_stays_inside_root_prefix(prefixed):
    prefixed.put_immutable("roi_staging/v1/a", b"a")
    prefixed.client.put_object(Bucket="paleofishes", Key="roi_staging/v1/outside", Body=b"o")
    assert prefixed.delete_prefix("roi_staging/v1/") == 1
    assert prefixed.client.head_object(Bucket="paleofishes", Key="roi_staging/v1/outside")


@pytest.mark.parametrize("bad", ["ichthyolith_imagery", "/ichthyolith_imagery/"])
def test_root_prefix_shape_is_validated(bad):
    with pytest.raises(ValueError):
        ObjectStore(object(), "b", root_prefix=bad)


# --- streamed files -----------------------------------------------------------------------

def test_put_immutable_file_streams_multipart_and_round_trips(prefixed, tmp_path):
    big = tmp_path / "ff.png"
    big.write_bytes(bytes(range(256)) * (40 * 1024 + 7))  # ~10 MB: above boto3's 8 MB multipart threshold
    ref = prefixed.put_immutable_file("fullframe_fullres/S/F.png", big, content_type="image/png")
    assert ref.outcome is PutOutcome.WRITTEN and ref.sha256 == sha(big.read_bytes())
    again = prefixed.put_immutable_file("fullframe_fullres/S/F.png", big)
    assert again.outcome is PutOutcome.ALREADY_PRESENT
    out = prefixed.get_file("fullframe_fullres/S/F.png", tmp_path / "dl" / "ff.png")
    assert out.read_bytes() == big.read_bytes()


def test_put_immutable_file_refuses_different_content(prefixed, tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_bytes(b"a"), b.write_bytes(b"b")
    prefixed.put_immutable_file("k", a)
    with pytest.raises(ImmutableKeyConflict):
        prefixed.put_immutable_file("k", b)


def test_get_file_detects_mismatch(prefixed, tmp_path):
    prefixed.put_immutable("k", b"good")
    prefixed.client.put_object(Bucket="paleofishes", Key="ichthyolith_imagery/k", Body=b"bad",
                               Metadata={"sha256": sha(b"good")})
    with pytest.raises(ValueError, match="sha256"):
        prefixed.get_file("k", tmp_path / "k")


def test_put_replaceable_file_overwrites(prefixed, tmp_path):
    f = tmp_path / "c.png"
    f.write_bytes(b"v1")
    prefixed.put_replaceable_file("roi_chips/c.png", f)
    f.write_bytes(b"v2")
    assert prefixed.put_replaceable_file("roi_chips/c.png", f).sha256 == sha(b"v2")
    assert prefixed.get("roi_chips/c.png") == b"v2"


def test_list_keys_exists_delete_and_move_immutable(store):
    store.put_immutable("inbox/a.tif", b"image-a")
    store.put_immutable("inbox/b.tif", b"image-b")
    assert store.exists("inbox/a.tif")
    assert store.list_keys("inbox/") == ["inbox/a.tif", "inbox/b.tif"]

    res = store.move_immutable("inbox/a.tif", "done/a.tif")
    assert res.sha256 == sha(b"image-a")
    assert not store.exists("inbox/a.tif")
    assert store.get("done/a.tif") == b"image-a"

    # Conflict at destination must leave inbox file untouched
    store.put_immutable("done/b.tif", b"different-bytes")
    with pytest.raises(ImmutableKeyConflict):
        store.move_immutable("inbox/b.tif", "done/b.tif")
    assert store.exists("inbox/b.tif")
    assert store.get("done/b.tif") == b"different-bytes"
