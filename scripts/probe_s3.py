#!/usr/bin/env python3
"""Probe an S3 endpoint for the behaviours ichthyoflow relies on (or refuses to).

Usage:
    S3_ENDPOINT=http://127.0.0.1:9000 AWS_ACCESS_KEY_ID=... AWS_SECRET_ACCESS_KEY=... \
        python scripts/probe_s3.py [bucket] [--create-bucket]
    python scripts/probe_s3.py paleofishes --s3cfg ~/s3cfg/sa-paleofishes.s3cfg --root-prefix ichthyolith_imagery/
    python scripts/probe_s3.py --storage-toml ../cocostudio/configs/labelstudio/ls_auth.toml --https-suppress

The bucket is created only with --create-bucket (local servers); never on VAST.

Required (the pipeline depends on these):
  - user metadata round-trips (x-amz-meta-sha256, x-amz-meta-mask-sha256)
  - HEAD of a missing key is a clean 404
  - ObjectStore.put_immutable: write, idempotent re-put, conflict refusal
  - prefix delete
Informational only (never relied on):
  - whether `If-None-Match: *` is honoured on PUT
Writes only beneath `_probe/` in the bucket and deletes it afterwards.
"""

from __future__ import annotations

import argparse
import os
import sys
import uuid

from botocore.exceptions import ClientError

from ichthyoflow.stores.config import StoreConfig
from ichthyoflow.stores.s3 import ImmutableKeyConflict, PutOutcome


def main() -> int:
    args = argparse.ArgumentParser()
    args.add_argument("bucket", nargs="?", default=None, help="bucket (default: from config / env)")
    src = args.add_mutually_exclusive_group()
    src.add_argument("--s3cfg", help="s3cmd config file with endpoint and keys")
    src.add_argument("--storage-toml", help="cocostudio-style secrets TOML with a [[storage]] entry")
    args.add_argument("--root-prefix", default=None, help="e.g. ichthyolith_imagery/")
    args.add_argument("--https-suppress", action="store_true", help="use http for an https endpoint (VAST + boto3)")
    args.add_argument("--create-bucket", action="store_true", help="create the bucket if missing (local only)")
    opts = args.parse_args()
    if opts.s3cfg:
        cfg = StoreConfig.from_s3cfg(opts.s3cfg, bucket=opts.bucket or "ichthyoflow-probe",
                                     root_prefix=opts.root_prefix or "")
    elif opts.storage_toml:
        cfg = StoreConfig.from_storage_toml(opts.storage_toml, bucket=opts.bucket,
                                            root_prefix=opts.root_prefix, https_suppress=opts.https_suppress)
    else:
        env = dict(os.environ)
        env.setdefault("ICHTHYOFLOW_S3_BUCKET", opts.bucket or "ichthyoflow-probe")
        env.setdefault("ICHTHYOFLOW_S3_ENDPOINT", env.get("S3_ENDPOINT", ""))
        if opts.root_prefix is not None:
            env["ICHTHYOFLOW_S3_ROOT_PREFIX"] = opts.root_prefix
        cfg = StoreConfig.from_env(env)
    bucket = cfg.bucket
    client = cfg.client()
    try:
        client.head_bucket(Bucket=bucket)
    except ClientError:
        if not opts.create_bucket:
            print(f"bucket {bucket!r} not reachable; pass --create-bucket for a local server")
            return 2
        client.create_bucket(Bucket=bucket)
    store = cfg.store(client)
    prefix = f"_probe/{uuid.uuid4().hex}/"
    failures = 0

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal failures
        failures += not ok
        print(f"  [{'ok' if ok else 'FAIL'}] {name}{': ' + detail if detail else ''}")

    print(f"endpoint={client.meta.endpoint_url} bucket={bucket} root_prefix={cfg.root_prefix!r}")
    print("required:")
    key = prefix + "chip.png"
    mask_sha = "a1b2c3d4" + "0" * 56
    r1 = store.put_immutable(key, b"bytes-1", content_type="image/png", metadata={"mask-sha256": mask_sha})
    check("put_immutable writes", r1.outcome is PutOutcome.WRITTEN)
    meta = store.head_metadata(key) or {}
    check("x-amz-meta-sha256 round-trips", meta.get("sha256") == r1.sha256, str(meta))
    check("x-amz-meta-mask-sha256 round-trips", meta.get("mask-sha256") == mask_sha)
    check("get_verified", store.get_verified(key) == b"bytes-1")
    check("re-put same bytes is a no-op", store.put_immutable(
        key, b"bytes-1", metadata={"mask-sha256": mask_sha}).outcome is PutOutcome.ALREADY_PRESENT)
    try:
        store.put_immutable(key, b"bytes-2")
        check("different bytes are refused", False)
    except ImmutableKeyConflict:
        check("different bytes are refused", store.get(key) == b"bytes-1")
    check("HEAD of a missing key is None", store.head_metadata(prefix + "missing") is None)

    print("informational (not relied on):")
    try:
        client.put_object(Bucket=bucket, Key=store.full_key(key), Body=b"bytes-3", IfNoneMatch="*")
        honoured = False
    except ClientError as error:
        honoured = error.response["Error"]["Code"] in ("PreconditionFailed", "412")
    print(f"  If-None-Match: * honoured on existing key: {honoured}")
    if not honoured:
        print("  (an ignored precondition overwrote the probe object; expected on some servers)")

    check("delete_prefix cleans up", store.delete_prefix(prefix) >= 1 and store.head_metadata(key) is None)
    print("PASS" if failures == 0 else f"{failures} FAILURE(S)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
