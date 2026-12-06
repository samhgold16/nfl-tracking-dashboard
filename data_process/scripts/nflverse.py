"""
Download the nflverse tables that supplement the tracking data
"""

from __future__ import annotations
import argparse
import shutil
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
URL = "https://github.com/nflverse/nflverse-data/releases/download"
SEASONS = list(range(2018, 2026))  # tracking covers 2018-2025

# get relevant data sources for each year
def targets(seasons):
    """(url, local relative path, s3 relative key)"""
    out = [
        (f"{URL}/schedules/games.csv", "games.csv", "games/games.csv"),
        (f"{URL}/players/players.parquet", "players.parquet", "players/players.parquet"),
    ]
    for s in seasons:
        name = f"play_by_play_{s}.parquet"
        out.append((f"{URL}/pbp/{name}", f"pbp/{name}", f"pbp/season={s}/{name}"))
    return out

def download(url, dest, retries=3):
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "nfl-tracking-lake"})
            with urllib.request.urlopen(req, timeout=120) as r, tmp.open("wb") as fh:
                shutil.copyfileobj(r, fh, length=1 << 20)
            tmp.replace(dest)
            return dest.stat().st_size
        except Exception as e:
            print(f"    attempt {attempt} failed: {e}", flush=True)
            if attempt == retries:
                raise
            time.sleep(3 * attempt)
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seasons", nargs="*", type=int, default=SEASONS)
    ap.add_argument("--out", default=str(REPO / "data" / "nflverse"))
    ap.add_argument("--force", action="store_true", help="re-download files that already exist")
    ap.add_argument("--upload", action="store_true", help="also copy to s3://<bucket>/nflverse/")
    ap.add_argument("--bucket", default="sam-final-project-6000")
    args = ap.parse_args()

    out = Path(args.out)
    files = targets(args.seasons)
    failed = []
    for url, rel, _ in files:
        dest = out / rel
        if dest.exists() and not args.force:
            print(f"have  {rel} ({dest.stat().st_size / 1e6:.1f} MB)")
            continue
        print(f"get   {rel} ...", flush=True)
        try:
            size = download(url, dest)
            print(f"      {size / 1e6:.1f} MB")
        except Exception as e:
            failed.append((rel, str(e)))

    if failed:
        print("\nFailed downloads:")
        for rel, err in failed:
            print(f"  {rel}: {err}")
        sys.exit(1)

    # saving to s3 bucket
    if args.upload:
        import boto3

        s3 = boto3.client("s3")
        for _, rel, key in files:
            print(f"put   s3://{args.bucket}/nflverse/{key}", flush=True)
            s3.upload_file(str(out / rel), args.bucket, f"nflverse/{key}")

    print(f"\ndone: {len(files)} files in {out}")


if __name__ == "__main__":
    main()
