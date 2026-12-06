#!/usr/bin/env python3
"""
Build the clean tracking table from the raw CSVs and write it to S3 as Parquet.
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
DATA = REPO / "data"
INVENTORY_DB = DATA / "inventory.duckdb"
NFLVERSE = DATA / "nflverse"

# same set-up as inventory script
file_folders = {
    "ex2": {"style": "camel", "team": "team", "team_style": "home_away", "tier": "full_field",    "priority": 2},
    "ex3": {"style": "camel", "team": "team", "team_style": "home_away", "tier": "partial_field", "priority": 3},
    "ex5": {"style": "camel", "team": "club", "team_style": "abbr",      "tier": "full_field",    "priority": 1},
    "ex6": {"style": "camel", "team": "team", "team_style": "abbr",      "tier": "full_field",    "priority": 1},
    "ex7": {"style": "snake", "team": None,   "team_style": "none",      "tier": "players_only",  "priority": 4},
}
data_columns = {
    "camel": {"game_id": "gameId", "play_id": "playId", "nfl_id": "nflId", "frame_id": "frameId",
              "jersey": "jerseyNumber", "direction": "playDirection"},
    "snake": {"game_id": "game_id", "play_id": "play_id", "nfl_id": "nfl_id", "frame_id": None,
              "jersey": None, "direction": None},
}
MOVEMENT = ["x", "y", "s", "a", "dis", "o", "dir"]
FIELD_WIDTH = 160 / 3  # 53.33 yards


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def lit(s: str) -> str:
    return "'" + str(s).replace("'", "''") + "'"


# S3 helper
def list_csvs(folder: str) -> list[str]:
    s3 = boto3.client("s3", region_name=REGION)
    paths = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=f"{folder}/"):
        for obj in page.get("Contents", []):
            name = obj["Key"].rsplit("/", 1)[-1]
            if name.lower().endswith(".csv") and not name.startswith("._"):
                paths.append(f"s3://{BUCKET}/{obj['Key']}")
    return sorted(paths)


def prefix_has_objects(prefix: str) -> bool:
    s3 = boto3.client("s3", region_name=REGION)
    return s3.list_objects_v2(Bucket=BUCKET, Prefix=f"{prefix}/", MaxKeys=1).get("KeyCount", 0) > 0


def delete_prefix(prefix: str) -> int:
    """Delete every object under <prefix>/ (only ever called for the clean output prefix)."""
    if not prefix or prefix.startswith(("ex", "nflverse")):
        sys.exit(f"Refusing to delete prefix {prefix!r}")
    s3 = boto3.client("s3", region_name=REGION)
    n = 0
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=f"{prefix}/"):
        keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
        if keys:
            s3.delete_objects(Bucket=BUCKET, Delete={"Objects": keys})
            n += len(keys)
    return n


# connection and lookup tables
def connect(memory_limit: str, threads: int, s3: bool = True) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute(f"SET memory_limit = '{memory_limit}'")
    con.execute(f"SET threads = {threads}")
    (DATA / "duckdb_tmp").mkdir(parents=True, exist_ok=True)
    con.execute(f"SET temp_directory = '{DATA / 'duckdb_tmp'}'")
    if s3:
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


def build_lookups(con, inventory_db: Path, nflverse: Path) -> None:
    """Small tables the per-file queries join against."""
    folders = ", ".join(lit(f) for f in file_folders)
    con.execute(f"ATTACH {lit(inventory_db)} AS inv (READ_ONLY)")
    con.execute(f"""
        CREATE TEMP TABLE nv_games AS
        SELECT TRY_CAST(old_game_id AS BIGINT) AS game_id, TRY_CAST(season AS INTEGER) AS season,
               TRY_CAST(week AS INTEGER) AS week, game_type, gameday, home_team, away_team,
               TRY_CAST(home_score AS INTEGER) AS home_score, TRY_CAST(away_score AS INTEGER) AS away_score
        FROM read_csv({lit(nflverse / 'games.csv')}, header = true, all_varchar = true)
    """)

    # Season, week and teams for every tracked game. Preseason games aren't in nflverse.
    con.execute(f"""
        CREATE TEMP TABLE game_meta AS
        SELECT t.game_id,
               coalesce(g.season, CASE WHEN (t.game_id // 10000) % 100 >= 8 THEN t.game_id // 1000000
                                       ELSE t.game_id // 1000000 - 1 END)::INTEGER AS season,
               coalesce(g.week, 0)                                                 AS week,
               CASE WHEN g.game_type IS NULL THEN 'PRE'
                    WHEN g.game_type = 'REG' THEN 'REG' ELSE 'POST' END            AS season_type,
               g.game_type, g.gameday, g.home_team, g.away_team, g.home_score, g.away_score
        FROM (SELECT DISTINCT game_id FROM inv.plays WHERE folder IN ({folders})) t
        LEFT JOIN nv_games g ON g.game_id = t.game_id
    """)

    # Plays found in more than one folder: keep the folder with more players (then priority).
    priorities = ", ".join(f"({lit(f)}, {v['priority']})" for f, v in file_folders.items())
    con.execute(f"""
        CREATE TEMP TABLE drop_plays AS
        WITH ranked AS (
            SELECT p.folder, p.game_id, p.play_id,
                   count(*) OVER (PARTITION BY p.game_id, p.play_id) AS n_sources,
                   row_number() OVER (PARTITION BY p.game_id, p.play_id
                                      ORDER BY p.n_players DESC, pr.priority ASC) AS rank
            FROM inv.plays p JOIN (VALUES {priorities}) pr(folder, priority) USING (folder))
        SELECT folder, game_id, play_id FROM ranked WHERE n_sources > 1 AND rank > 1
    """)

    # ex7: earliest timestamp of each play, the zero point for its frame numbers
    con.execute("""
        CREATE TEMP TABLE ex7_start AS
        SELECT game_id, play_id, min(first_time) AS start_ts
        FROM inv.player_play WHERE folder = 'ex7'
        GROUP BY game_id, play_id
    """)


def folders_with_duplicates(con) -> set[str]:
    rows = con.execute("SELECT DISTINCT folder FROM inv.player_play WHERE n_rows > span_frames").fetchall()
    # Only folders with real frame numbers can be de-duplicated on (game, play, player, frame)
    return {r[0] for r in rows if r[0] in file_folders and data_columns[file_folders[r[0]]["style"]]["frame_id"]}


# converting raw file to clean parquet
def clean_select(folder: str, path: str, dedup: bool) -> str:
    src = file_folders[folder]
    k = data_columns[src["style"]]

    def raw(col):
        return f'"{col}"'

    nfl_id = f"TRY_CAST(TRY_CAST({raw(k['nfl_id'])} AS DOUBLE) AS INTEGER)"
    team_raw = raw(src["team"]) if src["team"] else "NULL::VARCHAR"
    football = f"coalesce(lower({team_raw}) = 'football', false)" if src["team"] else "false"
    movement = ",\n".join(f"TRY_CAST({raw(c)} AS FLOAT) AS {c}" for c in MOVEMENT)
    std = f"""
        SELECT
            '{folder}' AS source,
            TRY_CAST({raw(k['game_id'])} AS BIGINT) AS game_id,
            TRY_CAST({raw(k['play_id'])} AS INTEGER) AS play_id,
            {nfl_id} AS nfl_id,
            {f"TRY_CAST({raw(k['frame_id'])} AS INTEGER)" if k['frame_id'] else 'NULL::INTEGER'} AS frame_id,
            TRY_CAST(replace(rtrim("time", 'Z'), 'T', ' ') AS TIMESTAMP)  AS ts,
            {movement},
            CASE WHEN "event" IN ('None', 'NA') THEN NULL ELSE "event" END AS event,
            {team_raw} AS team_raw,
            {f"TRY_CAST(TRY_CAST({raw(k['jersey'])} AS DOUBLE) AS SMALLINT)" if k['jersey'] else 'NULL::SMALLINT'} AS jersey_number,
            {f"lower({raw(k['direction'])})" if k['direction'] else 'NULL::VARCHAR'} AS play_direction,
            ({nfl_id} IS NULL OR {football}) AS is_ball
        FROM read_csv({lit(path)}, header = true, all_varchar = true)
    """

    if src["team_style"] == "home_away":
        team = ("CASE lower(r.team_raw) WHEN 'home' THEN g.home_team "
                "WHEN 'away' THEN g.away_team END")
    elif src["team_style"] == "abbr":
        team = "CASE WHEN r.is_ball THEN NULL ELSE r.team_raw END"
    else:
        team = "NULL::VARCHAR"

    if k["frame_id"]:
        frame = "r.frame_id"
        ex7_join = ""
    else:
        frame = "(((epoch_ms(r.ts) - epoch_ms(st.start_ts)) / 100.0)::INTEGER + 1)"
        ex7_join = "LEFT JOIN ex7_start st ON st.game_id = r.game_id AND st.play_id = r.play_id"

    def flip(expr_left, col):
        return (f"(CASE r.play_direction WHEN 'left' THEN {expr_left} "
                f"WHEN 'right' THEN r.{col} END)::FLOAT AS {col}_std")

    qualify = (f"QUALIFY row_number() OVER (PARTITION BY r.game_id, r.play_id, r.nfl_id, r.frame_id "
               f"ORDER BY r.ts) = 1") if dedup else ""

    return f"""
        SELECT g.season, g.week, g.season_type,
               r.game_id, r.play_id, r.nfl_id, {frame} AS frame_id, r.ts,
               r.x, r.y, r.s, r.a, r.dis, r.o, r.dir,
               {flip('120 - r.x', 'x')},
               {flip(f'{FIELD_WIDTH} - r.y', 'y')},
               {flip('(r.o + 180) % 360', 'o')},
               {flip('(r.dir + 180) % 360', 'dir')},
               r.event, {team} AS team, r.jersey_number, r.play_direction, r.is_ball,
               r.source, '{src['tier']}' AS tier
        FROM ({std}) r
        JOIN game_meta g ON g.game_id = r.game_id
        {ex7_join}
        WHERE r.play_id IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM drop_plays d
                          WHERE d.folder = '{folder}' AND d.game_id = r.game_id AND d.play_id = r.play_id)
        {qualify}
        ORDER BY r.game_id, r.play_id, r.nfl_id, frame_id
    """


def write_file(con, folder: str, path: str, out_root: str, dedup: bool) -> int:
    stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0].replace(" ", "_")
    sql = clean_select(folder, path, dedup)
    return con.execute(f"""
        COPY ({sql}) TO {lit(out_root + '/tracking')}
        (FORMAT parquet, COMPRESSION zstd, PARTITION_BY (season, week),
         FILENAME_PATTERN '{folder}_{stem}_{{i}}', OVERWRITE_OR_IGNORE true)
    """).fetchone()[0]


# reference table
def write_reference_tables(con, out_root: str, nflverse: Path, ex3_files: list[str]) -> None:
    if not out_root.startswith("s3://"):  # local test output needs real folders
        for sub in ("games", "plays", "players"):
            Path(out_root, sub).mkdir(parents=True, exist_ok=True)
    folders = ", ".join(lit(f) for f in file_folders)
    tiers = ", ".join(f"({lit(f)}, {lit(v['tier'])})" for f, v in file_folders.items())
    con.execute(f"""
        CREATE TEMP TABLE kept_plays AS
        SELECT p.folder AS source, t.tier, p.game_id, p.play_id, p.n_players, p.has_ball
        FROM inv.plays p
        JOIN (VALUES {tiers}) t(folder, tier) USING (folder)
        WHERE p.folder IN ({folders})
          AND NOT EXISTS (SELECT 1 FROM drop_plays d
                          WHERE d.folder = p.folder AND d.game_id = p.game_id AND d.play_id = p.play_id)
    """)

    con.execute(f"""
        COPY (
            SELECT m.*, s.sources, s.tracked_plays
            FROM game_meta m
            JOIN (SELECT game_id, list_sort(list_distinct(list(source))) AS sources,
                         count(*) AS tracked_plays
                  FROM kept_plays GROUP BY game_id) s USING (game_id)
            ORDER BY m.game_id
        ) TO {lit(out_root + '/games/games.parquet')} (FORMAT parquet, COMPRESSION zstd)
    """)

    con.execute(f"""
        COPY (
            SELECT k.game_id, k.play_id, k.source, k.tier, k.n_players, k.has_ball,
                   b.qtr, b.down, b.ydstogo, b.yardline_100, b.game_seconds_remaining, b.order_sequence,
                   b.play_type, b.posteam, b.defteam, b.yards_gained, b."desc" AS description
            FROM kept_plays k
            LEFT JOIN (
                SELECT TRY_CAST(old_game_id AS BIGINT) AS game_id, TRY_CAST(play_id AS INTEGER) AS play_id,
                       qtr, down, ydstogo, yardline_100, game_seconds_remaining, order_sequence,
                       play_type, posteam, defteam, yards_gained, "desc"
                FROM read_parquet({lit(str(nflverse) + '/pbp/play_by_play_*.parquet')}, union_by_name = true)
            ) b ON b.game_id = k.game_id AND b.play_id = k.play_id
            ORDER BY k.game_id, k.play_id
        ) TO {lit(out_root + '/plays/plays.parquet')} (FORMAT parquet, COMPRESSION zstd)
    """)

    # ex3 (2018) uses an older id scheme that nflverse doesn't have; its raw files carry names.
    legacy = "SELECT NULL::INTEGER AS nfl_id, NULL::VARCHAR AS display_name, NULL::VARCHAR AS position WHERE false"
    if ex3_files:
        files = "[" + ", ".join(lit(p) for p in ex3_files) + "]"
        legacy = f"""
            SELECT TRY_CAST(TRY_CAST("nflId" AS DOUBLE) AS INTEGER) AS nfl_id,
                   any_value("displayName") AS display_name, any_value("position") AS position
            FROM read_csv({files}, header = true, all_varchar = true, union_by_name = true)
            WHERE TRY_CAST(TRY_CAST("nflId" AS DOUBLE) AS INTEGER) IS NOT NULL
            GROUP BY 1
        """
    con.execute(f"""
        COPY (
            WITH ids AS (
                SELECT nfl_id::INTEGER AS nfl_id, list_sort(list_distinct(list(folder))) AS sources
                FROM inv.player_play
                WHERE folder IN ({folders}) AND NOT is_ball AND nfl_id IS NOT NULL
                GROUP BY nfl_id),
            nv AS (
                SELECT TRY_CAST(nfl_id AS INTEGER) AS nfl_id, gsis_id, display_name, position
                FROM read_parquet({lit(nflverse / 'players.parquet')})
                WHERE TRY_CAST(nfl_id AS INTEGER) IS NOT NULL),
            legacy AS ({legacy})
            SELECT i.nfl_id,
                   coalesce(nv.display_name, lg.display_name) AS display_name,
                   coalesce(nv.position, lg.position)         AS position,
                   nv.gsis_id,
                   CASE WHEN nv.nfl_id IS NULL AND lg.nfl_id IS NOT NULL THEN 'legacy_2018'
                        ELSE 'nfl_id' END                     AS id_scheme,
                   i.sources
            FROM ids i
            LEFT JOIN nv ON nv.nfl_id = i.nfl_id
            LEFT JOIN legacy lg ON lg.nfl_id = i.nfl_id
            ORDER BY i.nfl_id
        ) TO {lit(out_root + '/players/players.parquet')} (FORMAT parquet, COMPRESSION zstd)
    """)


def expected_rows(con, folders: list[str], dedup_folders: set[str]) -> int:
    """Raw rows kept, from the inventory: all player-plays not in drop_plays, minus extra copies."""
    flist = ", ".join(lit(f) for f in folders)
    dlist = ", ".join(lit(f) for f in dedup_folders) or "''"
    return con.execute(f"""
        SELECT sum(CASE WHEN pp.folder IN ({dlist}) AND pp.n_rows > pp.span_frames
                        THEN pp.span_frames ELSE pp.n_rows END)::BIGINT
        FROM inv.player_play pp
        WHERE pp.folder IN ({flist})
          AND NOT EXISTS (SELECT 1 FROM drop_plays d
                          WHERE d.folder = pp.folder AND d.game_id = pp.game_id AND d.play_id = pp.play_id)
    """).fetchone()[0]


# --------------------------------------------------------------------------- #
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--folders", nargs="*", default=list(file_folders), help="default: all")
    ap.add_argument("--max-files", type=int, default=None, help="per folder, for a quick test")
    ap.add_argument("--prefix", default="clean", help="output prefix in the bucket (default: clean)")
    ap.add_argument("--overwrite", action="store_true", help="delete everything under the prefix first")
    ap.add_argument("--memory-limit", default="4GB")
    ap.add_argument("--threads", type=int, default=2)
    args = ap.parse_args()

    out_root = f"s3://{BUCKET}/{args.prefix}"
    if prefix_has_objects(args.prefix):
        if not args.overwrite:
            sys.exit(f"{out_root}/ already has files. Rerun with --overwrite to replace them.")
        log(f"deleted {delete_prefix(args.prefix)} existing objects under {out_root}/")

    con = connect(args.memory_limit, args.threads)
    build_lookups(con, INVENTORY_DB, NFLVERSE)
    dedup_folders = folders_with_duplicates(con)
    n_drop = con.execute("SELECT count(*) FROM drop_plays").fetchone()[0]
    log(f"{n_drop} plays dropped as duplicates of another folder; "
        f"row de-duplication in: {sorted(dedup_folders) or 'none'}")

    start, total = time.time(), 0
    for folder in args.folders:
        paths = list_csvs(folder)
        if args.max_files:
            paths = paths[: args.max_files]
        for path in paths:
            t0 = time.time()
            n = write_file(con, folder, path, out_root, folder in dedup_folders)
            total += n
            log(f"{folder} {path.rsplit('/', 1)[-1]}: {n:,} rows in {time.time() - t0:.0f} s")

    log("writing games, plays, players ...")
    write_reference_tables(con, out_root, NFLVERSE, list_csvs("ex3"))

    log(f"wrote {total:,} tracking rows in {(time.time() - start) / 60:.1f} min -> {out_root}/")
    if not args.max_files:
        exp = expected_rows(con, args.folders, dedup_folders)
        status = "matches" if exp == total else f"DIFFERS by {total - exp:+,}"
        log(f"expected from the inventory: {exp:,} rows ({status})")
    con.close()


if __name__ == "__main__":
    main()
