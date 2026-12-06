#!/usr/bin/env python3
"""
Print what the Athena DDL must match: the partition folder names under clean/tracking/ and the
column types inside each clean Parquet file. Reads S3 only; writes nothing.

Run on EC2 from the repo root:  python athena/check_schema.py
"""

import boto3
import duckdb

BUCKET = "sam-final-project-6000"
REGION = "us-east-1"
s3 = boto3.client("s3", region_name=REGION)


def subfolders(prefix: str) -> list[str]:
    """Names of the 'folders' directly under an S3 prefix, e.g. ['season=2018', ...]."""
    resp = s3.list_objects_v2(Bucket=BUCKET, Prefix=prefix, Delimiter="/")
    return [p["Prefix"].rstrip("/").rsplit("/", 1)[-1] for p in resp.get("CommonPrefixes", [])]


def first_parquet(prefix: str) -> str:
    resp = s3.list_objects_v2(Bucket=BUCKET, Prefix=prefix)
    key = next(o["Key"] for o in resp["Contents"] if o["Key"].endswith(".parquet"))
    return f"s3://{BUCKET}/{key}"


# 1. Partition folders
seasons = subfolders("clean/tracking/")
print("season folders:", seasons)
for season in seasons:
    print(f"  {season}: {subfolders(f'clean/tracking/{season}/')}")

# 2. Column types inside the files (hive_partitioning = false: only what is physically in the file)
con = duckdb.connect()
con.execute("INSTALL httpfs; LOAD httpfs;")
c = boto3.Session().get_credentials().get_frozen_credentials()
con.execute(f"""
    CREATE OR REPLACE SECRET s3_lab (
        TYPE s3, KEY_ID '{c.access_key}', SECRET '{c.secret_key}',
        SESSION_TOKEN '{c.token}', REGION '{REGION}')
""")

files = {
    "tracking (one file)": first_parquet("clean/tracking/season=2022/"),
    "games": f"s3://{BUCKET}/clean/games/games.parquet",
    "plays": f"s3://{BUCKET}/clean/plays/plays.parquet",
    "players": f"s3://{BUCKET}/clean/players/players.parquet",
}
for name, path in files.items():
    print(f"\n{name}: {path}")
    rows = con.execute(f"DESCRIBE SELECT * FROM read_parquet('{path}', hive_partitioning = false)").fetchall()
    for column, dtype, *_ in rows:
        print(f"  {column:<24} {dtype}")

print(f"\nduckdb {duckdb.__version__}")
