"""
Build the dashboard's data extract: game.json, game_race.json and one JSON file per chosen play.
"""
import argparse
import json
from pathlib import Path

import boto3
import duckdb

BUCKET = "sam-final-project-6000"
REGION = "us-east-1"
GAME = 2022101610                       # BUF @ KC, 2022 week 6
PICKS = [79, 251, 675, 1182, 2208]      # chosen in dashboard/notebooks/pick_plays.ipynb
PRE_SNAP_S = 3.0                        # keep this much tracking before the snap (clips start ~2 s before)
LEADERS = 10                            # leaderboard rows kept (the page shows 5)
RACE_PLAYERS = 10                       # players in game_race.json: the final top 10
MAX_SPEED = 12.0                        # yd/s, same cap as analytics/spark_common.py
FPS = 10
OUT = Path(__file__).resolve().parent / "extract"


def connect(base):
    """DuckDB reading S3 with the instance's LabRole credentials, or a local folder (--base)."""
    con = duckdb.connect()
    con.execute("SET threads = 2")
    con.execute("SET memory_limit = '4GB'")
    if base.startswith("s3://"):
        con.execute("INSTALL httpfs; LOAD httpfs;")
        c = boto3.Session().get_credentials().get_frozen_credentials()
        con.execute(f"""
            CREATE OR REPLACE SECRET s3_lab (
                TYPE s3, KEY_ID '{c.access_key}', SECRET '{c.secret_key}',
                SESSION_TOKEN '{c.token}', REGION '{REGION}')
        """)
    return con


def rows(con, sql, params=None):
    """Run a query and return a list of dicts (column name -> value)."""
    cur = con.execute(sql, params or [])
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def short_name(name):
    """'Gabe Davis' -> 'G. Davis' (BRAND.md: players as 'J. Smith' in figures)."""
    first, _, rest = name.partition(" ")
    return f"{first[0]}. {rest}" if rest else name


def ordinal(n):
    return {1: "1st", 2: "2nd", 3: "3rd", 4: "4th"}.get(n, "")


def load_game(con, paths, game_id):
    g = rows(con, f"""
        SELECT game_id, season, week, home_team, away_team, home_score, away_score, tracked_plays
        FROM read_parquet('{paths["clean"]}/games/games.parquet') WHERE game_id = ?
    """, [game_id])
    if not g:
        raise SystemExit(f"game {game_id} not found in clean/games")
    return g[0]


def load_plays(con, paths, game, picks):
    """One row per chosen play: situation, scoreboard at the snap, LOS lines and leaders."""
    s = game["season"]
    found = rows(con, f"""
        WITH idx AS (
            SELECT DISTINCT play_id, play_index
            FROM read_parquet('{paths["analytics"]}/game_running/season={s}/*.parquet')
            WHERE game_id = $game),
        pbp AS (
            SELECT TRY_CAST(play_id AS INTEGER) AS play_id, "time" AS clock, yrdln,
                   home_team, away_team, posteam, posteam_score, defteam_score
            FROM read_parquet('{paths["nflverse"]}/pbp/season={s}/play_by_play_{s}.parquet')
            WHERE TRY_CAST(old_game_id AS BIGINT) = $game)
        SELECT p.game_id, p.play_id::INT AS play_id, idx.play_index,
               p.qtr::INT AS qtr, b.clock, p.down::INT AS down, p.ydstogo::INT AS ydstogo,
               b.yrdln, p.posteam, p.defteam, b.home_team, b.away_team,
               (CASE WHEN b.posteam = b.home_team THEN b.posteam_score ELSE b.defteam_score END)::INT
                   AS home_score,
               (CASE WHEN b.posteam = b.away_team THEN b.posteam_score ELSE b.defteam_score END)::INT
                   AS away_score,
               p.play_type, p.yards_gained::INT AS yards_gained, p.description,
               ps.play_direction, ps.los_x, ps.line_to_gain_x, ps.snap_frame, ps.los_gap,
               ps.fastest_nfl_id, ps.fastest_speed::DOUBLE AS fastest_speed,
               ps.farthest_nfl_id, ps.farthest_yards
        FROM read_parquet('{paths["clean"]}/plays/plays.parquet') p
        JOIN read_parquet('{paths["analytics"]}/play_summary/season={s}/*.parquet') ps
          ON ps.game_id = p.game_id AND ps.play_id = p.play_id
        LEFT JOIN idx ON idx.play_id = p.play_id
        LEFT JOIN pbp b ON b.play_id = p.play_id
        WHERE p.game_id = $game AND p.play_id IN (SELECT unnest($picks))
        ORDER BY idx.play_index
    """, {"game": game["game_id"], "picks": picks})
    missing = set(picks) - {r["play_id"] for r in found}
    if missing:
        raise SystemExit(f"plays not found (clean/plays + play_summary): {sorted(missing)}")
    return found


def load_frames(con, paths, game, play):
    """The play's tracking rows from PRE_SNAP_S before the snap to the end, rounded for size."""
    first = play["snap_frame"] - int(PRE_SNAP_S * FPS)
    return rows(con, f"""
        SELECT nfl_id, frame_id,
               round(x::DOUBLE, 2) AS x, round(y::DOUBLE, 2) AS y,
               round(s::DOUBLE, 3) AS s, round(dis::DOUBLE, 4) AS dis,
               event, team, jersey_number::INT AS jersey_number, is_ball
        FROM read_parquet('{paths["clean"]}/tracking/season={game["season"]}/week={game["week"]}/*.parquet')
        WHERE game_id = ? AND play_id = ? AND frame_id >= ?
        ORDER BY frame_id, is_ball, nfl_id
    """, [game["game_id"], play["play_id"], first])


def load_leaders(con, paths, game, play_index):
    """Top LEADERS players by yards after the snap, after play `play_index` (empty for 0)."""
    return rows(con, f"""
        SELECT rank_yards AS rank, nfl_id, team, round(yards_so_far, 1) AS yards,
               round(top_speed_so_far::DOUBLE, 2) AS top_speed
        FROM read_parquet('{paths["analytics"]}/game_running/season={game["season"]}/*.parquet')
        WHERE game_id = ? AND play_index = ?
        ORDER BY rank_yards, yards_so_far DESC, nfl_id
        LIMIT {LEADERS}
    """, [game["game_id"], play_index])


def load_players(con, paths, ids):
    return {r["nfl_id"]: r for r in rows(con, f"""
        SELECT nfl_id, display_name, position
        FROM read_parquet('{paths["clean"]}/players/players.parquet')
        WHERE nfl_id IN (SELECT unnest(?))
    """, [sorted(ids)])}


def load_race(con, paths, game):
    """The whole game for the Game tab, from analytics/game_running:
        plays:   every tracked play in game order: {play_index, play_id, qtr, minute}, where
                 minute is the game minute at the snap (0 = kickoff, 60 = end of regulation)
        players: the final top RACE_PLAYERS by yards run after the snap: {rank, nfl_id, name,
                 short, position, team, yards, plays, top_speed, yards_so_far}, where
                 yards_so_far[i] is the player's total after plays[i] (null before the first one)
        leaders: for each play, the nfl_id(s) ranked first after it (ties share first)
    """
    s, gid = game["season"], game["game_id"]
    running = f"read_parquet('{paths['analytics']}/game_running/season={s}/*.parquet')"
    plays = rows(con, f"""
        SELECT DISTINCT g.play_index, g.play_id, p.qtr::INT AS qtr,
               round(CASE WHEN p.qtr <= 4 THEN (3600 - p.game_seconds_remaining) / 60
                          ELSE 60 + (600 - p.game_seconds_remaining) / 60 END, 3) AS minute
        FROM {running} g
        JOIN read_parquet('{paths["clean"]}/plays/plays.parquet') p
          ON p.game_id = g.game_id AND p.play_id = g.play_id
        WHERE g.game_id = ?
        ORDER BY g.play_index
    """, [gid])
    last = plays[-1]["play_index"]
    top = rows(con, f"""
        SELECT rank_yards AS rank, nfl_id, team, round(yards_so_far, 1) AS yards,
               plays_so_far AS plays, round(top_speed_so_far::DOUBLE, 2) AS top_speed
        FROM {running}
        WHERE game_id = ? AND play_index = ?
        ORDER BY rank_yards, yards_so_far DESC, nfl_id
        LIMIT {RACE_PLAYERS}
    """, [gid, last])
    ids = [r["nfl_id"] for r in top]
    so_far = {}
    for r in rows(con, f"""
        SELECT nfl_id, play_index, round(yards_so_far, 1) AS yards
        FROM {running}
        WHERE game_id = ? AND nfl_id IN (SELECT unnest(?))
    """, [gid, ids]):
        so_far[(r["nfl_id"], r["play_index"])] = r["yards"]
    first = {r["play_index"]: r["ids"] for r in rows(con, f"""
        SELECT play_index, list(nfl_id ORDER BY nfl_id) AS ids
        FROM {running}
        WHERE game_id = ? AND rank_yards = 1
        GROUP BY play_index
    """, [gid])}

    names = load_players(con, paths, ids)
    players = []
    for r in top:
        p = names.get(r["nfl_id"], {"display_name": str(r["nfl_id"]), "position": ""})
        players.append({**r, "name": p["display_name"], "short": short_name(p["display_name"]),
                        "position": p["position"],
                        "yards_so_far": [so_far.get((r["nfl_id"], q["play_index"])) for q in plays]})
    return {"game_id": gid, "plays": plays, "players": players,
            "leaders": [first.get(q["play_index"], []) for q in plays]}


def load_pass_model(con, paths, game_id):
    """The pass/run model's output for this game (analytics/build_pass_model.py): P(pass) per
    play, and how many plays it called right. Empty if the model hasn't been built."""
    try:
        found = rows(con, f"""
            SELECT play_id::INT AS play_id, prob_pass::DOUBLE AS prob_pass, prediction = label AS correct
            FROM read_parquet('{paths["analytics"]}/pass_predictions/*.parquet')
            WHERE game_id = ?
        """, [game_id])
    except duckdb.Error as e:
        print(f"no pass predictions ({type(e).__name__}): the page shows no model")
        return {}, None
    summary = {"plays": len(found), "correct": sum(r["correct"] for r in found)} if found else None
    return {r["play_id"]: round(r["prob_pass"], 3) for r in found}, summary


def leaders_from_frames(frames, snap_frame):
    """Fastest and farthest player, with the page's rules (dashboard/play_stats.js) and Spark's:
    frames at or after the snap; speed only where s < MAX_SPEED; distance = sum of dis."""
    top, dist = {}, {}
    for f in frames:
        if f["is_ball"] or f["frame_id"] < snap_frame:
            continue
        i = f["nfl_id"]
        dist[i] = dist.get(i, 0.0) + (f["dis"] or 0.0)
        if f["s"] is not None and f["s"] < MAX_SPEED:
            top[i] = max(top.get(i, 0.0), f["s"])
    fastest = max(top, key=top.get)
    farthest = max(dist, key=dist.get)
    return fastest, top[fastest], farthest, dist[farthest]


def check(play, frames):
    """Problems with one play's extract, as a list of messages (empty = all good)."""
    problems = []
    snap = play["snap_frame"]
    if not any(f["frame_id"] == snap and f["event"] == "ball_snap" for f in frames):
        problems.append(f"no ball_snap event on snap_frame {snap}")
    if not any(f["is_ball"] for f in frames):
        problems.append("no football rows")
    fastest, speed, farthest, yards = leaders_from_frames(frames, snap)
    if fastest != play["fastest_nfl_id"] or abs(speed - play["fastest_speed"]) > 0.01:
        problems.append(f"fastest {fastest} {speed:.2f} vs play_summary "
                        f"{play['fastest_nfl_id']} {play['fastest_speed']:.2f}")
    if farthest != play["farthest_nfl_id"] or abs(yards - play["farthest_yards"]) > 0.05:
        problems.append(f"farthest {farthest} {yards:.2f} vs play_summary "
                        f"{play['farthest_nfl_id']} {play['farthest_yards']:.2f}")
    return problems


def label(play):
    """The play picker's text: 'Q2 4:12 · BUF 3rd & 7 · pass, 25 yds'."""
    return (f"Q{play['qtr']} {play['clock']} · {play['posteam']} {ordinal(play['down'])} & "
            f"{play['ydstogo']} · {play['play_type']}, {play['yards_gained']} yds")


def main():
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("--game", type=int, default=GAME)
    ap.add_argument("--plays", type=int, nargs="+", default=PICKS)
    ap.add_argument("--base", default=f"s3://{BUCKET}",
                    help="folder holding clean/, analytics/, nflverse/ (a local copy for testing)")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()

    paths = {k: f"{args.base}/{k}" for k in ("clean", "analytics", "nflverse")}
    con = connect(args.base)
    game = load_game(con, paths, args.game)
    plays = load_plays(con, paths, game, args.plays)
    print(f"{game['away_team']} @ {game['home_team']} ({game['game_id']}): "
          f"{len(plays)} plays {[p['play_id'] for p in plays]}")

    prob_pass, model_summary = load_pass_model(con, paths, game["game_id"])
    out_plays = args.out / "plays"
    out_plays.mkdir(parents=True, exist_ok=True)
    all_ok = True
    for play in plays:
        frames = load_frames(con, paths, game, play)
        before = load_leaders(con, paths, game, play["play_index"] - 1)
        after = load_leaders(con, paths, game, play["play_index"])

        # Names for everyone on the field or on either leaderboard
        teams = {f["nfl_id"]: (f["team"], f["jersey_number"]) for f in frames if not f["is_ball"]}
        teams.update({r["nfl_id"]: (r["team"], teams.get(r["nfl_id"], (None, None))[1])
                      for r in before + after})
        names = load_players(con, paths, teams)
        players = {}
        for i, (team, jersey) in teams.items():
            # fallback for an id missing from clean/players (shouldn't happen for 2022)
            p = names.get(i, {"display_name": f"No. {jersey}", "position": ""})
            players[i] = {"name": p["display_name"], "short": short_name(p["display_name"]),
                          "position": p["position"], "team": team, "jersey": jersey}

        problems = check(play, frames)
        if abs(play["los_gap"] or 0) > 1:
            problems.append(f"los_gap {play['los_gap']:.2f} yd (football and nflverse LOS disagree)")
        all_ok &= not problems

        meta = {k: play[k] for k in (
            "game_id", "play_id", "play_index", "qtr", "clock", "down", "ydstogo", "yrdln",
            "posteam", "defteam", "home_team", "away_team", "home_score", "away_score",
            "play_type", "yards_gained", "description", "play_direction", "los_x",
            "line_to_gain_x", "snap_frame", "fastest_nfl_id", "fastest_speed",
            "farthest_nfl_id", "farthest_yards")}
        meta["prob_pass"] = prob_pass.get(play["play_id"])    # null without the model
        meta["first_frame"] = min(f["frame_id"] for f in frames)
        meta["last_frame"] = max(f["frame_id"] for f in frames)
        doc = {
            "meta": meta,
            "players": players,
            "leaders_before": [{k: r[k] for k in ("rank", "nfl_id", "yards", "top_speed")} for r in before],
            "leaders_after": [{k: r[k] for k in ("rank", "nfl_id", "yards", "top_speed")} for r in after],
            "frames": frames,
        }
        path = out_plays / f"{game['game_id']}_{play['play_id']}.json"
        path.write_text(json.dumps(doc, separators=(",", ":")))

        seconds = (meta["last_frame"] - play["snap_frame"]) / FPS
        print(f"  play {play['play_id']:>5} (#{play['play_index']}): {len(frames):,} rows, "
              f"{len(players)} players, {seconds:.1f} s after the snap, "
              f"{path.stat().st_size / 1024:,.0f} KB · {label(play)}")
        for p in problems:
            print(f"      CHECK: {p}")

    game_doc = {k: game[k] for k in ("game_id", "season", "week", "home_team", "away_team",
                                     "home_score", "away_score", "tracked_plays")}
    game_doc["pass_model"] = model_summary    # {plays, correct} for this game, or null
    game_doc["plays"] = [{"play_id": p["play_id"], "play_index": p["play_index"], "label": label(p)}
                         for p in plays]
    (args.out / "game.json").write_text(json.dumps(game_doc, indent=1))

    race = load_race(con, paths, game)
    (args.out / "game_race.json").write_text(json.dumps(race, separators=(",", ":")))
    lead = race["players"][0]
    led = sum(lead["nfl_id"] in ids for ids in race["leaders"])
    print(f"game_race.json: {len(race['plays'])} plays, top {len(race['players'])} players · "
          f"final leader {lead['name']} {lead['yards']:,.0f} yds, first after {led} plays")
    print(f"wrote {args.out}/game.json and {len(plays)} play files"
          f" · {'all checks passed' if all_ok else 'SEE CHECK LINES ABOVE'}")


if __name__ == "__main__":
    main()
