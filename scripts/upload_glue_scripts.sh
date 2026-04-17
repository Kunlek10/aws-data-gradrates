#!/usr/bin/env bash
# Upload Glue PySpark scripts and configs to the data lake bucket.
set -euo pipefail

AWS_REGION="${AWS_REGION:-us-east-1}"
AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
DATA_LAKE_BUCKET="tx-grad-rates-${AWS_ACCOUNT_ID}-${AWS_REGION}"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"

echo "Uploading Glue scripts to s3://${DATA_LAKE_BUCKET}/glue-scripts/"
aws s3 cp "${REPO_ROOT}/glue/jobs/raw_to_processed.py" \
  "s3://${DATA_LAKE_BUCKET}/glue-scripts/raw_to_processed.py"
aws s3 cp "${REPO_ROOT}/glue/jobs/processed_to_curated.py" \
  "s3://${DATA_LAKE_BUCKET}/glue-scripts/processed_to_curated.py"
aws s3 cp "${REPO_ROOT}/glue/configs/column_mappings.json" \
  "s3://${DATA_LAKE_BUCKET}/glue-scripts/column_mappings.json"
echo "Done."
