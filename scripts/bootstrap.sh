#!/usr/bin/env bash
# One-time setup: creates the S3 artifacts bucket that CloudFormation needs before deploying nested stacks.
set -euo pipefail

AWS_REGION="${AWS_REGION:-us-east-1}"
AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
ARTIFACTS_BUCKET="tx-grad-rates-artifacts-${AWS_ACCOUNT_ID}-${AWS_REGION}"

echo "Creating artifacts bucket: ${ARTIFACTS_BUCKET}"

if aws s3api head-bucket --bucket "${ARTIFACTS_BUCKET}" 2>/dev/null; then
  echo "Bucket already exists, skipping creation."
else
  if [[ "${AWS_REGION}" == "us-east-1" ]]; then
    aws s3api create-bucket --bucket "${ARTIFACTS_BUCKET}" --region "${AWS_REGION}"
  else
    aws s3api create-bucket \
      --bucket "${ARTIFACTS_BUCKET}" \
      --region "${AWS_REGION}" \
      --create-bucket-configuration LocationConstraint="${AWS_REGION}"
  fi
  aws s3api put-bucket-versioning \
    --bucket "${ARTIFACTS_BUCKET}" \
    --versioning-configuration Status=Enabled
  aws s3api put-public-access-block \
    --bucket "${ARTIFACTS_BUCKET}" \
    --public-access-block-configuration \
      BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
  echo "Artifacts bucket created and secured."
fi

echo "ARTIFACTS_BUCKET=${ARTIFACTS_BUCKET}"
echo "Run scripts/deploy.sh to deploy all stacks."
