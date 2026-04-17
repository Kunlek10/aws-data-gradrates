import json
import logging
import os
from datetime import datetime, timezone

import boto3

from tea_client import download_report

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

s3 = boto3.client("s3")
sns = boto3.client("sns")

BUCKET = os.environ["DATA_LAKE_BUCKET"]
ALERT_TOPIC = os.environ.get("ALERT_TOPIC_ARN", "")

REPORT_TYPES = ["cohort_grad_rates", "district_profile", "campus_profile"]


def lambda_handler(event, context):
    year = event.get("year", datetime.now(timezone.utc).year - 1)
    report_types = event.get("report_types", REPORT_TYPES)
    dry_run = event.get("dry_run", False)

    results = {"year": year, "uploaded": [], "failed": []}

    for report_type in report_types:
        try:
            logger.info("Downloading %s for year %d", report_type, year)
            result = download_report(report_type, year)

            s3_key = f"raw/tea_raw/{year}/{report_type}/{result.filename}"

            if not dry_run:
                s3.put_object(
                    Bucket=BUCKET,
                    Key=s3_key,
                    Body=result.content,
                    ContentType=result.content_type,
                    Tagging=(
                        f"year={year}&report_type={report_type}"
                        f"&source_url={result.source_url[:200]}"
                        f"&download_timestamp={datetime.now(timezone.utc).isoformat()}"
                    ),
                )
                logger.info("Uploaded s3://%s/%s (%d bytes)", BUCKET, s3_key, len(result.content))

            results["uploaded"].append({"report_type": report_type, "s3_key": s3_key, "bytes": len(result.content)})

        except Exception as exc:
            logger.error("Failed to download/upload %s/%d: %s", report_type, year, exc, exc_info=True)
            results["failed"].append({"report_type": report_type, "error": str(exc)})

    if results["failed"] and ALERT_TOPIC:
        sns.publish(
            TopicArn=ALERT_TOPIC,
            Subject=f"[tx-grad-rates] Extraction failures for year {year}",
            Message=json.dumps(results, indent=2),
        )

    logger.info("Extraction complete: %d uploaded, %d failed", len(results["uploaded"]), len(results["failed"]))

    if results["failed"] and not results["uploaded"]:
        raise RuntimeError(f"All extractions failed for year {year}: {results['failed']}")

    return results
