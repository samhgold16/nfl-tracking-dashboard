#!/usr/bin/env python3
"""
Scan every raw tracking CSV once and save two summary tables to data/inventory.duckdb
"""

from __future__ import annotations
import argparse
import sys
import time
from pathlib import Path
import boto3
import duckdb

BUCKET = "sam-final-project-6000"
REGION = "us-east-1"
REPO = Path(__file__).resolve().parents[1]
DB_PATH = REPO / "data" / "inventory.duckdb"

# Raw folder -> how its columns are named. Files are listed from S3 per folder
# (macOS "._*" metadata files are skipped).
file_folders = {
    "ex2": {"style": "camel", "team": "team"},
    "ex3": {"style": "camel", "team": "team"},
    "ex5": {"style": "camel", "team": "club"},
    "ex6": {"style": "camel", "team": "team"},
    "ex7": {"style": "snake", "team": None},
}
data_columns = {
    "camel": {"game_id": "gameId", "play_id": "playId", "nfl_id": "nflId", "frame_id": "frameId"},
    "snake": {"game_id": "game_id", "play_id": "play_id", "nfl_id": "nfl_id", "frame_id": None},
}
# Events that show where each clip starts and stops; counted per player-play
EVENTS = ["pass_forward", "tackle", "out_of_bounds", "touchdown", "pass_outcome_caught",
          "pass_outcome_incomplete", "qb_sack", "kickoff", "punt"]


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def list_csvs(folder: str) -> list[str]:
    s3 = boto3.client("s3", region_name=REGION)
    paths = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=f"{folder}/"):
        for obj in page.get("Contents", []):
            name = obj["Key"].rsplit("/", 1)[-1]
            if name.lower().endswith(".csv") and not name.startswith("._"):
                paths.append(f"s3://{BUCKET}/{obj['Key']}")
    return sorted(paths)


def standard_select(folder: str, paths: list[str]) -> str:
    """Every folder in one shape: keys, frame, time, event, team, football flag."""
    src = file_folders[folder]
    k = data_columns[src["style"]]
    nfl_id = f'TRY_CAST(TRY_CAST("{k["nfl_id"]}" AS DOUBLE) AS BIGINT)'
    frame_id = f'TRY_CAST("{k["frame_id"]}" AS INTEGER)' if k["frame_id"] else "NULL::INTEGER"
    team = f'"{src["team"]}"' if src["team"] else "NULL::VARCHAR"
    football = f"coalesce(lower({team}) = 'football', false)" if src["team"] else "false"
    files = "[" + ", ".join(f"'{p}'" for p in paths) + "]"
    return f"""
        SELECT
            '{folder}' AS folder,
            TRY_CAST("{k['game_id']}" AS BIGINT) AS game_id,
            TRY_CAST("{k['play_id']}" AS BIGINT) AS play_id,
            {nfl_id} AS nfl_id,
            {frame_id} AS frame_id,
            -- all five time formats parse once the T and a trailing Z are removed
            TRY_CAST(replace(rtrim("time", 'Z'), 'T', ' ') AS TIMESTAMP) AS ts,
            CASE WHEN "event" IN ('None', 'NA') THEN NULL ELSE "event" END AS event,
            {team} AS team,
            ({nfl_id} IS NULL OR {football}) AS is_ball
        FROM read_csv({files}, header = true, all_varchar = true, union_by_name = true)
    """


def summary_select(folder: str, paths: list[str]) -> str:
    """One row per player per play. Only simple aggregates (count/min/max), so DuckDB can
    spill to disk instead of running out of memory.

    span_frames = how many 0.1 s frames the clip covers, from the frame ids (or, for ex7,
    from the first and last timestamp). n_rows > span_frames means duplicate rows;
    n_rows < span_frames means missing frames.
    """
    event_counts = ",\n".join(f"count(*) FILTER (WHERE event = '{e}')   AS n_{e}" for e in EVENTS)
    return f"""
        SELECT folder, game_id, play_id, nfl_id,
               bool_or(is_ball) AS is_ball,
               any_value(team) AS team,
               count(*) AS n_rows,
               min(frame_id) AS first_frame,
               max(frame_id) AS last_frame,
               min(ts) AS first_time,
               max(ts) AS last_time,
               coalesce(max(frame_id) - min(frame_id) + 1,
                        ((epoch_ms(max(ts)) - epoch_ms(min(ts))) / 100.0)::BIGINT + 1) AS span_frames,
               min(frame_id) FILTER (WHERE event = 'ball_snap') AS snap_frame,
               count(*) FILTER (WHERE event = 'ball_snap') > 0 AS has_snap,
        {event_counts}
        FROM ({standard_select(folder, paths)}) t
        WHERE game_id IS NOT NULL AND play_id IS NOT NULL
        GROUP BY folder, game_id, play_id, nfl_id
    """


PLAYS_SQL = """
    CREATE OR REPLACE TABLE plays AS
    SELECT folder, game_id, play_id,
           CASE WHEN (game_id // 10000) % 100 >= 8 THEN game_id // 1000000
                ELSE game_id // 1000000 - 1 END AS season,
           count(*) FILTER (WHERE NOT is_ball) AS n_players,
           bool_or(is_ball) AS has_ball,
           sum(n_rows)::BIGINT AS n_rows,
           bool_or(has_snap) AS has_snap
    FROM player_play
    GROUP BY folder, game_id, play_id
"""


def connect(memory_limit: str, threads: int) -> duckdb.DuckDBPyConnection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DB_PATH))
    con.execute(f"SET memory_limit = '{memory_limit}'")
    con.execute(f"SET threads = {threads}")              # each thread keeps its own partial results
    con.execute(f"SET temp_directory = '{DB_PATH.parent / 'duckdb_tmp'}'")
    con.execute("SET preserve_insertion_order = false")
    con.execute("INSTALL httpfs; LOAD httpfs;")
    c = boto3.Session().get_credentials()
    if c is None:
        sys.exit("No AWS credentials. Attach LabInstanceProfile to the instance.")
    c = c.get_frozen_credentials()
    con.execute(f"""
        CREATE OR REPLACE SECRET s3_lab (
            TYPE s3, KEY_ID '{c.access_key}', SECRET '{c.secret_key}',
            SESSION_TOKEN '{c.token}', REGION '{REGION}')
    """)
    return con


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--folders", nargs="*", default=list(file_folders), help="default: all")
    ap.add_argument("--memory-limit", default="4GB")
    ap.add_argument("--threads", type=int, default=2)
    args = ap.parse_args()

    con = connect(args.memory_limit, args.threads)
    start = time.time()
    for i, folder in enumerate(args.folders):
        paths = list_csvs(folder)
        log(f"{folder}: {len(paths)} files ...")
        t0 = time.time()
        sql = summary_select(folder, paths)
        if i == 0:
            con.execute(f"CREATE OR REPLACE TABLE player_play AS {sql}")
        else:
            con.execute(f"INSERT INTO player_play {sql}")
        log(f"{folder}: done in {time.time() - t0:.0f} s")

    con.execute(PLAYS_SQL)
    n_pp, n_raw = con.execute("SELECT count(*), sum(n_rows)::BIGINT FROM player_play").fetchone()
    n_plays = con.execute("SELECT count(*) FROM plays").fetchone()[0]
    con.close()
    log(f"{n_raw:,} raw rows -> {n_pp:,} player-plays, {n_plays:,} plays "
        f"in {(time.time() - start) / 60:.1f} min -> {DB_PATH}")


if __name__ == "__main__":
    main()