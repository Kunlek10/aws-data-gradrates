#!/usr/bin/env bash
# Deploy all CloudFormation stacks in dependency order.
set -euo pipefail

AWS_REGION="${AWS_REGION:-us-east-1}"
AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
ARTIFACTS_BUCKET="tx-grad-rates-artifacts-${AWS_ACCOUNT_ID}-${AWS_REGION}"
ENVIRONMENT="${ENVIRONMENT:-prod}"
NOTIFICATION_EMAIL="${NOTIFICATION_EMAIL:?Set NOTIFICATION_EMAIL env var}"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"

echo "Deploying tx-grad-rates pipeline to ${AWS_REGION} (${ENVIRONMENT})"

# Upload CFN templates to artifacts bucket
echo "Uploading CloudFormation templates..."
aws s3 sync "${REPO_ROOT}/cfn/" "s3://${ARTIFACTS_BUCKET}/cfn/" --quiet

deploy_stack() {
  local stack_name="$1"
  local template="$2"
  shift 2
  local params=("$@")

  echo "Deploying stack: ${stack_name}"
  aws cloudformation deploy \
    --stack-name "${stack_name}" \
    --template-file "${template}" \
    --parameter-overrides "${params[@]}" \
    --capabilities CAPABILITY_NAMED_IAM \
    --region "${AWS_REGION}" \
    --no-fail-on-empty-changeset \
    --tags Project=tx-grad-rates Environment="${ENVIRONMENT}"
  echo "  ${stack_name} deployed."
}

# 1. Storage
deploy_stack \
  "tx-grad-rates-storage-${ENVIRONMENT}" \
  "${REPO_ROOT}/cfn/stacks/01-storage-stack.yaml" \
  "Environment=${ENVIRONMENT}"

DATA_LAKE_BUCKET=$(aws cloudformation describe-stacks \
  --stack-name "tx-grad-rates-storage-${ENVIRONMENT}" \
  --query "Stacks[0].Outputs[?OutputKey=='DataLakeBucketName'].OutputValue" \
  --output text --region "${AWS_REGION}")
KMS_KEY_ARN=$(aws cloudformation describe-stacks \
  --stack-name "tx-grad-rates-storage-${ENVIRONMENT}" \
  --query "Stacks[0].Outputs[?OutputKey=='KMSKeyArn'].OutputValue" \
  --output text --region "${AWS_REGION}")

# 2. IAM
deploy_stack \
  "tx-grad-rates-iam-${ENVIRONMENT}" \
  "${REPO_ROOT}/cfn/stacks/02-iam-stack.yaml" \
  "DataLakeBucket=${DATA_LAKE_BUCKET}" \
  "KMSKeyArn=${KMS_KEY_ARN}" \
  "Environment=${ENVIRONMENT}"

EXTRACTOR_ROLE=$(aws cloudformation describe-stacks \
  --stack-name "tx-grad-rates-iam-${ENVIRONMENT}" \
  --query "Stacks[0].Outputs[?OutputKey=='LambdaExtractorRoleArn'].OutputValue" \
  --output text --region "${AWS_REGION}")
ORCHESTRATOR_ROLE=$(aws cloudformation describe-stacks \
  --stack-name "tx-grad-rates-iam-${ENVIRONMENT}" \
  --query "Stacks[0].Outputs[?OutputKey=='LambdaOrchestratorRoleArn'].OutputValue" \
  --output text --region "${AWS_REGION}")
GLUE_ETL_ROLE=$(aws cloudformation describe-stacks \
  --stack-name "tx-grad-rates-iam-${ENVIRONMENT}" \
  --query "Stacks[0].Outputs[?OutputKey=='GlueETLRoleArn'].OutputValue" \
  --output text --region "${AWS_REGION}")
GLUE_CRAWLER_ROLE=$(aws cloudformation describe-stacks \
  --stack-name "tx-grad-rates-iam-${ENVIRONMENT}" \
  --query "Stacks[0].Outputs[?OutputKey=='GlueCrawlerRoleArn'].OutputValue" \
  --output text --region "${AWS_REGION}")

# Upload Glue scripts before deploying Glue stack
echo "Uploading Glue scripts..."
aws s3 cp "${REPO_ROOT}/glue/jobs/raw_to_processed.py" \
  "s3://${DATA_LAKE_BUCKET}/glue-scripts/raw_to_processed.py"
aws s3 cp "${REPO_ROOT}/glue/jobs/processed_to_curated.py" \
  "s3://${DATA_LAKE_BUCKET}/glue-scripts/processed_to_curated.py"
aws s3 cp "${REPO_ROOT}/glue/configs/column_mappings.json" \
  "s3://${DATA_LAKE_BUCKET}/glue-scripts/column_mappings.json"

# 3. Pipeline (Lambda + EventBridge + SNS)
deploy_stack \
  "tx-grad-rates-pipeline-${ENVIRONMENT}" \
  "${REPO_ROOT}/cfn/stacks/03-pipeline-stack.yaml" \
  "DataLakeBucket=${DATA_LAKE_BUCKET}" \
  "LambdaExtractorRoleArn=${EXTRACTOR_ROLE}" \
  "LambdaOrchestratorRoleArn=${ORCHESTRATOR_ROLE}" \
  "ArtifactsBucket=${ARTIFACTS_BUCKET}" \
  "NotificationEmail=${NOTIFICATION_EMAIL}" \
  "Environment=${ENVIRONMENT}"

# 4. Glue
deploy_stack \
  "tx-grad-rates-glue-${ENVIRONMENT}" \
  "${REPO_ROOT}/cfn/stacks/04-glue-stack.yaml" \
  "DataLakeBucket=${DATA_LAKE_BUCKET}" \
  "GlueETLRoleArn=${GLUE_ETL_ROLE}" \
  "GlueCrawlerRoleArn=${GLUE_CRAWLER_ROLE}" \
  "Environment=${ENVIRONMENT}"

# 5. Athena
deploy_stack \
  "tx-grad-rates-athena-${ENVIRONMENT}" \
  "${REPO_ROOT}/cfn/stacks/05-athena-stack.yaml" \
  "DataLakeBucket=${DATA_LAKE_BUCKET}" \
  "KMSKeyArn=${KMS_KEY_ARN}" \
  "Environment=${ENVIRONMENT}"

echo ""
echo "All stacks deployed successfully!"
echo "Data lake bucket: ${DATA_LAKE_BUCKET}"
echo ""
echo "Next steps:"
echo "  1. Backfill historical data: aws lambda invoke --function-name tx-grad-rates-extractor-${ENVIRONMENT} \\"
echo "       --payload '{\"year\": 2020}' response.json"
echo "  2. Open Athena console -> workgroup tx-grad-rates-wg-${ENVIRONMENT} to run named queries"
echo "  3. Set up QuickSight: connect Athena data source to tx_graduation_rates_db"
