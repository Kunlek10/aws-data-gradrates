"""
Glue ETL Job: processed -> curated
Reads all years from processed zone, joins, aggregates, writes analytics tables to curated zone.
"""
import sys
from datetime import datetime, timezone

from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.context import SparkContext
from pyspark.sql import functions as F, Window

args = getResolvedOptions(sys.argv, [
    "JOB_NAME",
    "DATA_LAKE_BUCKET",
    "GLUE_DATABASE",
])

sc = SparkContext()
glueContext = GlueContext(sc)
spark = glueContext.spark_session
job = Job(glueContext)
job.init(args["JOB_NAME"], args)

BUCKET = args["DATA_LAKE_BUCKET"]


def read_processed(report_type: str):
    path = f"s3://{BUCKET}/processed/tea_cleaned/*/report_type={report_type}/"
    try:
        df = spark.read.parquet(path)
        print(f"Read processed/{report_type}: {df.count()} rows")
        return df
    except Exception as e:
        print(f"Warning: could not read {report_type}: {e}")
        return None


# --- Table 1: grad_rates_by_district ---
# One row per district per year with all grad rate columns

district_df = read_processed("district_profile")
cohort_df = read_processed("cohort_grad_rates")

if district_df is None and cohort_df is None:
    raise RuntimeError("No district data found in processed zone.")

district_frames = [df for df in [district_df, cohort_df] if df is not None]
all_districts = district_frames[0]
for df in district_frames[1:]:
    shared_cols = list(set(all_districts.columns) & set(df.columns))
    all_districts = all_districts.select(shared_cols).unionByName(
        df.select(shared_cols), allowMissingColumns=True
    )

# Deduplicate: keep latest ingestion per district+year
window = Window.partitionBy("district_id", "year").orderBy(F.col("ingestion_timestamp").desc())
grad_by_district = (
    all_districts
    .withColumn("_rn", F.row_number().over(window))
    .filter(F.col("_rn") == 1)
    .drop("_rn", "report_type", "ingestion_timestamp")
)

grad_by_district_path = f"s3://{BUCKET}/curated/tea_analytics/grad_rates_by_district/"
grad_by_district.write.partitionBy("year").mode("overwrite").parquet(grad_by_district_path)
print(f"Wrote grad_rates_by_district: {grad_by_district.count()} rows")


# --- Table 2: grad_rates_demographic_summary ---
# Unpivot demographic columns into rows for easier dashboard filtering

DEMOGRAPHIC_COLS = {
    "african_american": "grad_rate_afam",
    "hispanic": "grad_rate_hisp",
    "white": "grad_rate_white",
    "economically_disadvantaged": "grad_rate_econ",
    "english_learner": "grad_rate_el",
    "all_students": "grad_rate_total",
}

demo_frames = []
for group_name, col_name in DEMOGRAPHIC_COLS.items():
    if col_name in grad_by_district.columns:
        frame = grad_by_district.select(
            F.col("district_id"),
            F.col("district_name"),
            F.col("year"),
            F.lit(group_name).alias("demographic_group"),
            F.col(col_name).alias("grad_rate"),
            F.col("cohort_size").alias("cohort_count"),
        ).filter(F.col("grad_rate").isNotNull())
        demo_frames.append(frame)

if demo_frames:
    demo_summary = demo_frames[0]
    for df in demo_frames[1:]:
        demo_summary = demo_summary.unionByName(df)

    demo_path = f"s3://{BUCKET}/curated/tea_analytics/grad_rates_demographic_summary/"
    demo_summary.write.partitionBy("year").mode("overwrite").parquet(demo_path)
    print(f"Wrote grad_rates_demographic_summary: {demo_summary.count()} rows")


# --- Table 3: grad_rates_trends ---
# Pivot for year-over-year trend analysis; one row per district, years as columns

years = [row.year for row in grad_by_district.select("year").distinct().orderBy("year").collect()]
pivot_exprs = [
    F.first(F.when(F.col("year") == y, F.col("grad_rate_total"))).alias(f"grad_rate_{y}")
    for y in years
]

trends = (
    grad_by_district
    .groupBy("district_id", "district_name", "county_name", "region_number")
    .agg(*pivot_exprs)
)

trends_path = f"s3://{BUCKET}/curated/tea_analytics/grad_rates_trends/"
trends.write.mode("overwrite").parquet(trends_path)
print(f"Wrote grad_rates_trends: {trends.count()} rows")

job.commit()
