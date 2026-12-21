#!/usr/bin/env bash
# Create an Object-Lock-enabled bucket on RustFS (or any S3 API endpoint) for docket WORM delivery.
set -euo pipefail

: "${WORM_S3_ENDPOINT:=http://127.0.0.1:19000}"
: "${WORM_S3_BUCKET:=docket-worm}"
: "${WORM_S3_ACCESS_KEY:?set WORM_S3_ACCESS_KEY}"
: "${WORM_S3_SECRET_KEY:?set WORM_S3_SECRET_KEY}"
: "${WORM_S3_REGION:=us-east-1}"

export AWS_ACCESS_KEY_ID="$WORM_S3_ACCESS_KEY"
export AWS_SECRET_ACCESS_KEY="$WORM_S3_SECRET_KEY"
export AWS_DEFAULT_REGION="$WORM_S3_REGION"

aws_s3() { aws --endpoint-url "$WORM_S3_ENDPOINT" s3api "$@"; }

if aws_s3 head-bucket --bucket "$WORM_S3_BUCKET" >/dev/null 2>&1; then
  enabled="$(aws_s3 get-object-lock-configuration --bucket "$WORM_S3_BUCKET" \
    --query 'ObjectLockConfiguration.ObjectLockEnabled' --output text 2>/dev/null || true)"
  if [ "$enabled" = "Enabled" ]; then
    echo "bucket ready: $WORM_S3_BUCKET (Object Lock enabled)"
    exit 0
  fi
  echo "error: bucket '$WORM_S3_BUCKET' exists without Object Lock; use a new bucket name" >&2
  exit 1
fi

aws_s3 create-bucket --bucket "$WORM_S3_BUCKET" --object-lock-enabled-for-bucket >/dev/null
versions="$(aws_s3 get-bucket-versioning --bucket "$WORM_S3_BUCKET" --query 'Status' --output text)"
lock="$(aws_s3 get-object-lock-configuration --bucket "$WORM_S3_BUCKET" \
  --query 'ObjectLockConfiguration.ObjectLockEnabled' --output text)"
echo "created $WORM_S3_BUCKET: versioning=$versions object_lock=$lock"
