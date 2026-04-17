import logging
import os
import re

import boto3

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

glue = boto3.client("glue")

RAW_TO_PROCESSED_JOB = os.environ["RAW_TO_PROCESSED_JOB"]
BUCKET = os.environ["DATA_LAKE_BUCKET"]

# raw/tea_raw/{year}/{report_type}/{filename}
KEY_PATTERN = re.compile(r"raw/tea_raw/(\d{4})/([^/]+)/(.+)")


def lambda_handler(event, context):
    detail = event.get("detail", {})
    bucket = detail.get("bucket", {}).get("name", "")
    key = detail.get("object", {}).get("key", "")

    if bucket != BUCKET:
        logger.warning("Event from unexpected bucket %s, ignoring", bucket)
        return

    match = KEY_PATTERN.match(key)
    if not match:
        logger.warning("Key %s does not match expected pattern, ignoring", key)
        return

    year, report_type, filename = match.groups()

    # Deduplicate: skip if a job is already running for this year/report_type
    running = _get_running_jobs()
    job_tag = f"{year}_{report_type}"
    for run in running:
        if run.get("Arguments", {}).get("--YEAR") == year and \
           run.get("Arguments", {}).get("--REPORT_TYPE") == report_type:
            logger.info("Glue job already running for %s/%s, skipping", year, report_type)
            return

    logger.info("Starting Glue job for s3://%s/%s", bucket, key)
    response = glue.start_job_run(
        JobName=RAW_TO_PROCESSED_JOB,
        Arguments={
            "--SOURCE_BUCKET": bucket,
            "--SOURCE_KEY": key,
            "--YEAR": year,
            "--REPORT_TYPE": report_type,
            "--FILENAME": filename,
        },
    )
    job_run_id = response["JobRunId"]
    logger.info("Started job run %s for %s/%s", job_run_id, year, report_type)
    return {"job_run_id": job_run_id, "year": year, "report_type": report_type}


def _get_running_jobs() -> list:
    try:
        paginator = glue.get_paginator("get_job_runs")
        runs = []
        for page in paginator.paginate(JobName=RAW_TO_PROCESSED_JOB):
            for run in page.get("JobRuns", []):
                if run.get("JobRunState") in ("RUNNING", "STARTING", "STOPPING"):
                    runs.append(run)
        return runs
    except Exception:
        return []
