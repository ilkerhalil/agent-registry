# WORM S3 (Object Lock) — local development stack

`docket deliver-archive --s3` writes the audit archive, manifest and receipt with
`x-amz-object-lock-mode: COMPLIANCE` and a retain-until date. The target bucket must be
created with Object Lock enabled.

## Why RustFS here

MinIO's Docker images are no longer pullable from Docker Hub/Quay (the open-source server
is archived), so the local stack uses **RustFS**, which is S3-compatible and enforces
Object Lock. Garage does not implement versioning/Object Lock; SeaweedFS has open issues
where COMPLIANCE retention is accepted but version DELETE still succeeds. RustFS was
verified with `docket`'s delivery: the locked object reports `COMPLIANCE` + retain-until
and `DeleteObject --version-id` returns `AccessDenied: Object is under COMPLIANCE retention`.

Single-node RustFS is for local/dev/test only; production should use a real S3 bucket
with Object Lock (or Ceph RGW / certified WORM storage).

## Run locally

```bash
cd ops/worm-s3
export WORM_S3_ACCESS_KEY="$(openssl rand -hex 12)"
export WORM_S3_SECRET_KEY="$(openssl rand -hex 24)"
docker compose up -d
export WORM_S3_ENDPOINT=http://127.0.0.1:19000
export WORM_S3_BUCKET=docket-worm
export WORM_S3_REGION=us-east-1
export WORM_S3_PREFIX=docket-archive
ops/worm-s3/init-bucket.sh   # creates docket-worm with Object Lock enabled
```

`init-bucket.sh` uses the AWS CLI (`AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY` from the
`WORM_S3_*` values) and creates the bucket with `--object-lock-enabled-for-bucket`.
Use port 9000 instead by setting `WORM_S3_PORT=9000` and `WORM_S3_ENDPOINT=http://127.0.0.1:9000`
if it is free.

## Deliver and verify

```bash
docket deliver-archive audit.jsonl --s3
```

With `WORM_S3_ENDPOINT`/`WORM_S3_BUCKET`/`WORM_S3_ACCESS_KEY`/`WORM_S3_SECRET_KEY` set,
`--s3` sends three objects under `<prefix>/<timestamp>-<sha8>/`. Optional integration test:

```bash
WORM_S3_ENDPOINT=http://127.0.0.1:19000 \
WORM_S3_BUCKET=docket-worm WORM_S3_ACCESS_KEY=... WORM_S3_SECRET_KEY=... \
pytest -q tests/test_archive.py -k real_s3_object_lock
```

The integration test is skipped unless `WORM_S3_ENDPOINT` is set; it creates a unique
prefix per run. Never commit credentials: keep them in your shell or an untracked `.env`.
