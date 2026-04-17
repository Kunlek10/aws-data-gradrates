#!/usr/bin/env bash
# Package Lambda functions and layer as zip files, upload to S3 artifacts bucket.
set -euo pipefail

AWS_REGION="${AWS_REGION:-us-east-1}"
AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
ARTIFACTS_BUCKET="tx-grad-rates-artifacts-${AWS_ACCOUNT_ID}-${AWS_REGION}"
BUILD_DIR="$(mktemp -d)"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"

echo "Build dir: ${BUILD_DIR}"

# --- Package extractor Lambda ---
echo "Packaging extractor Lambda..."
EXTRACTOR_DIR="${BUILD_DIR}/extractor"
mkdir -p "${EXTRACTOR_DIR}"
cp "${REPO_ROOT}/lambda/extractor/"*.py "${EXTRACTOR_DIR}/"
pip install -r "${REPO_ROOT}/lambda/extractor/requirements.txt" \
  --target "${EXTRACTOR_DIR}" --quiet --upgrade
(cd "${EXTRACTOR_DIR}" && zip -r "${BUILD_DIR}/extractor.zip" . -q)
aws s3 cp "${BUILD_DIR}/extractor.zip" "s3://${ARTIFACTS_BUCKET}/lambda/extractor/extractor.zip"
echo "Uploaded extractor.zip"

# --- Package orchestrator Lambda ---
echo "Packaging orchestrator Lambda..."
ORCHESTRATOR_DIR="${BUILD_DIR}/orchestrator"
mkdir -p "${ORCHESTRATOR_DIR}"
cp "${REPO_ROOT}/lambda/orchestrator/"*.py "${ORCHESTRATOR_DIR}/"
(cd "${ORCHESTRATOR_DIR}" && zip -r "${BUILD_DIR}/orchestrator.zip" . -q)
aws s3 cp "${BUILD_DIR}/orchestrator.zip" "s3://${ARTIFACTS_BUCKET}/lambda/orchestrator/orchestrator.zip"
echo "Uploaded orchestrator.zip"

# --- Build requests layer (heavy dependencies, separate from function code) ---
echo "Building requests layer..."
LAYER_DIR="${BUILD_DIR}/layer/python"
mkdir -p "${LAYER_DIR}"
pip install requests==2.31.0 openpyxl==3.1.2 urllib3==2.0.7 pandas==2.1.4 \
  --target "${LAYER_DIR}" --quiet --upgrade
(cd "${BUILD_DIR}/layer" && zip -r "${BUILD_DIR}/requests-layer.zip" python/ -q)
aws s3 cp "${BUILD_DIR}/requests-layer.zip" "s3://${ARTIFACTS_BUCKET}/lambda/layers/requests-layer.zip"
echo "Uploaded requests-layer.zip"

rm -rf "${BUILD_DIR}"
echo "Lambda packaging complete."
