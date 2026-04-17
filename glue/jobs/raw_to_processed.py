"""
Glue ETL Job: raw -> processed
Reads raw CSV/Excel from S3, normalizes schema, writes Parquet to processed zone.
"""
import json
import sys
from datetime import datetime, timezone

import boto3
from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.context import SparkContext
from pyspark.sql import functions as F
from pyspark.sql.types import DoubleType, StringType

args = getResolvedOptions(sys.argv, [
    "JOB_NAME",
    "DATA_LAKE_BUCKET",
    "GLUE_DATABASE",
    "SOURCE_BUCKET",
    "SOURCE_KEY",
    "YEAR",
    "REPORT_TYPE",
])

sc = SparkContext()
glueContext = GlueContext(sc)
spark = glueContext.spark_session
job = Job(glueContext)
job.init(args["JOB_NAME"], args)

s3 = boto3.client("s3")
BUCKET = args["DATA_LAKE_BUCKET"]
SOURCE_KEY = args["SOURCE_KEY"]
YEAR = args["YEAR"]
REPORT_TYPE = args["REPORT_TYPE"]

# Load column mappings from the config stored in the Glue scripts path
mappings_obj = s3.get_object(Bucket=BUCKET, Key="glue-scripts/column_mappings.json")
COLUMN_MAPPINGS = json.loads(mappings_obj["Body"].read())


def build_alias_map(report_type: str) -> dict:
    """Returns {source_col_upper: canonical_name} for a given report type."""
    canonical_map = COLUMN_MAPPINGS.get(report_type, {}).get("canonical", {})
    alias_map = {}
    for canonical, sources in canonical_map.items():
        for src in sources:
            alias_map[src.upper().strip()] = canonical
    return alias_map


def normalize_columns(df, alias_map: dict):
    """Rename columns to canonical names, drop unrecognized columns."""
    normalized = {}
    for col in df.columns:
        canonical = alias_map.get(col.upper().strip())
        if canonical:
            normalized[col] = canonical
    select_exprs = [F.col(src).alias(dst) for src, dst in normalized.items()]
    if not select_exprs:
        raise ValueError(f"No recognized columns found. Available: {df.columns}")
    return df.select(select_exprs)


def read_source(bucket: str, key: str):
    s3_path = f"s3://{bucket}/{key}"
    if key.endswith(".xlsx") or key.endswith(".xls"):
        # Use pandas via spark to read Excel
        import pandas as pd
        import io
        obj = s3.get_object(Bucket=bucket, Key=key)
        content = obj["Body"].read()
        pdf = pd.read_excel(io.BytesIO(content), dtype=str)
        return spark.createDataFrame(pdf)
    else:
        return spark.read.option("header", "true").option("inferSchema", "false").csv(s3_path)


def cast_grad_rate_columns(df):
    grad_rate_cols = [c for c in df.columns if c.startswith("grad_rate_")]
    for col in grad_rate_cols:
        df = df.withColumn(col, F.col(col).cast(DoubleType()))
    if "cohort_size" in df.columns:
        df = df.withColumn("cohort_size", F.col("cohort_size").cast("integer"))
    return df


def add_metadata_columns(df, year: str, report_type: str) -> object:
    return (
        df
        .withColumn("year", F.lit(year).cast(StringType()))
        .withColumn("report_type", F.lit(report_type).cast(StringType()))
        .withColumn("ingestion_timestamp", F.lit(datetime.now(timezone.utc).isoformat()))
    )


def filter_invalid_rows(df):
    conditions = [F.col("district_id").isNotNull()]
    if "grad_rate_total" in df.columns:
        conditions.append(
            F.col("grad_rate_total").isNull()
            | ((F.col("grad_rate_total") >= 0) & (F.col("grad_rate_total") <= 100))
        )
    combined = conditions[0]
    for c in conditions[1:]:
        combined = combined & c
    return df.filter(combined)


# --- Main ---
print(f"Reading source: s3://{args['SOURCE_BUCKET']}/{SOURCE_KEY}")
raw_df = read_source(args["SOURCE_BUCKET"], SOURCE_KEY)
print(f"Raw row count: {raw_df.count()}, columns: {raw_df.columns}")

alias_map = build_alias_map(REPORT_TYPE)
normalized_df = normalize_columns(raw_df, alias_map)
typed_df = cast_grad_rate_columns(normalized_df)
filtered_df = filter_invalid_rows(typed_df)
final_df = add_metadata_columns(filtered_df, YEAR, REPORT_TYPE)

output_path = f"s3://{BUCKET}/processed/tea_cleaned/year={YEAR}/report_type={REPORT_TYPE}/"
print(f"Writing {final_df.count()} rows to {output_path}")

final_df.write.mode("overwrite").parquet(output_path)
print("Write complete.")

job.commit()
