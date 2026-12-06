"""
Settings shared by the Spark build scripts in analytics/: the cluster session, the S3 paths and
the data-quality caps. Every script imports them from here, so all tables use the same values:
    from spark_common import get_spark, CLEAN, ANALYTICS, MAX_SPEED, MAX_ACCEL
"""
import subprocess
import time

from pyspark.sql import SparkSession

BUCKET = "sam-final-project-6000"
CLEAN = f"s3a://{BUCKET}/clean"          # input: the clean layer (s3a:// is Hadoop's S3 connector)
ANALYTICS = f"s3a://{BUCKET}/analytics"  # output: tables built by these scripts

# Data-quality caps: readings at or above these are sensor spikes, not football.
MAX_SPEED = 12.0 
MAX_ACCEL = 10.0


def get_spark(app_name):
    """Connect to the standalone cluster (analytics/CLUSTER.md) and print its core count.

    Each worker offers Spark 2 cores and ~6.6 GiB:
      executor.cores 2   -> one executor per worker, using both of its cores
      executor.memory 5g -> leaves room for Spark's off-heap overhead and the worker process
      driver.memory 2g   -> the driver plans the work and receives small results only
    """
    master_ip = subprocess.check_output(["hostname", "-I"], text=True).split()[0]
    spark = (
        SparkSession.builder
        .appName(app_name)
        .master(f"spark://{master_ip}:7077")
        .config("spark.jars.packages", "org.apache.hadoop:hadoop-aws:3.5.0")
        .config("spark.executor.cores", "2")
        .config("spark.executor.memory", "5g")
        .config("spark.driver.memory", "2g")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("WARN")
    time.sleep(10)  # executors register a few seconds after the session starts
    print(f"Cores available: {spark.sparkContext.defaultParallelism}", flush=True)
    return spark
