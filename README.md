# DSAN 6000 Final Project: NFL tracking data, from raw events to a live dashboard

NFL Big Data Bowl player-tracking data (10 frames per second, one row per player per frame,
145 million rows) is cleaned into Parquet on S3, queried with Athena, analyzed with Spark on an
EC2 cluster, and shown in a Quarto dashboard that plays game film next to a synchronized 2D
field animation with live statistics. The demo game is BUF @ KC, 2022 week 6
(`game_id` 2022101610).

**Live dashboard:** [Github Pages](https://samhgold16.github.io/nfl-tracking-dashboard)

## Preview

![The dashboard's Play page: game film beside the 2D field, live stats and the game leaders](dashboard/preview.png)

The Play page at the end of BUF's 22-yard pass (Q1 14:22): game film beside the synchronized
2D field, live stats for the play, and the game leaderboard.

## Data

- **Big Data Bowl tracking:** five raw CSV folders (`ex2`, `ex3`, `ex5`, `ex6`, `ex7`) covering
  2018–2025, with different column names and field coverage (full field, partial field, players only).
- **nflverse:** games, players and play-by-play (2018–2025), joined to the tracking data for play
  context (down, distance, play type, game clock, line of scrimmage).

## Layout

```
data_process/
  requirements.txt         duckdb, boto3, polars, pyarrow, ipykernel
  scripts/
    nflverse.py            download nflverse games, players and play-by-play (2018–2025)
    build_inventory.py     one scan of the raw CSVs -> data/inventory.duckdb
    build_clean_data.py    raw CSVs -> clean Parquet (tracking partitioned by season/week, plus games, plays, players)
  notebooks/
    eda.ipynb              raw data inventory, schemas, duplicates
    eda_nflverse.ipynb     joins to nflverse, demo-game candidates
    eda_clean.ipynb        checks on the clean layer, first game leaderboard
athena/
  check_schema.py          prints partition folders and Parquet column types (run before the DDL)
  eda.sql                  all DDL: database, tracking/games/plays/players, player_play, game_running, play_summary
  data_checks.sql          row counts, partition pruning, bytes scanned, BUF @ KC leaders, analytics-table checks
analytics/
  requirements.txt         pyspark, numpy (on top of data_process/requirements.txt)
  spark_common.py          shared SparkSession settings, S3 paths, speed/acceleration caps
  build_player_play.py     tracking -> player_play (one row per game, play, player)
  build_play_summary.py    plays + tracking + player_play -> play_summary (one row per play)
  build_game_running.py    player_play -> game_running (2022: every player's totals after every play)
  build_pass_model.py      MLlib random forest: pass or run from the pre-snap alignment -> pass_predictions
  notebooks/
    spark_cluster.ipynb    cluster smoke test, BUF @ KC leaderboard, query plans, pruning
    analytics_checks.ipynb checks on the analytics tables
dashboard/
  index.qmd                the dashboard (Quarto, Observable JS): Play, Game and Report pages
  report.qmd               the project report (shown in the Report page, also at dashboard/report.html)
  references.bib           the report's sources (Chicago author-date)
  report.css               report styles
  report_figures/          the report's charts (from the presentation)
  field.js                 draws the field and players of one frame into an SVG (D3)
  views.js                 camera views: whole field, around the line, follow the ball
  playhead.js              the clock: drives the field from the film or a timer
  play_stats.js            live per-play stats (fastest player, farthest run, focal player)
  style.css                page styles
  preview.png              screenshot of the Play page (shown in this README)
  build_extract.py         S3 -> extract/ (game.json, game_race.json, one JSON per play)
  extract/                 the data the page loads
  media/                   five film clips and clips.csv (each clip's snap time)
  notebooks/
    pick_plays.ipynb       choosing the five demo plays
  dev/
    synthetic.js           made-up plays in the extract's shape (open the page with ?synthetic)
    field_demo.html        test page for field.js
    test_play_stats.mjs    Node tests for play_stats.js
    test_views.mjs         Node tests for views.js
visualization/
  tokens.json              colours, fonts, sizes, field geometry (read by Python and JS)
  BRAND.md                 how to use the tokens
  fonts/                   Barlow, Barlow Condensed, DM Mono (SIL OFL)
  reference/               design references from an earlier project
_quarto.yml                renders dashboard/index.qmd into _site/
index.html                 site root: redirects to dashboard/
.github/workflows/publish.yml  renders and deploys to GitHub Pages on push to main
```

## Running the pipeline (on EC2)

Scripts read and write `s3://sam-final-project-6000` using the instance's IAM role. Run from
the repo root, in order.

**1. Ingest and clean**

```bash
pip install -r data_process/requirements.txt
python data_process/scripts/nflverse.py --upload
python data_process/scripts/build_inventory.py
python data_process/scripts/build_clean_data.py
```

**2. Athena**

```bash
python athena/check_schema.py
```

Then, in the Athena console, run queries 1–5 of `athena/eda.sql` (database, tracking, games,
plays, players). Run queries 6–8 after the matching Spark builds in step 3, and use
`athena/data_checks.sql` to check the tables.

**3. Spark (on the cluster's master node)**

```bash
pip install -r analytics/requirements.txt
python analytics/build_player_play.py
python analytics/build_play_summary.py
python analytics/build_game_running.py
python analytics/build_pass_model.py
```

`build_play_summary.py` and `build_game_running.py` read `player_play`, and
`build_pass_model.py` reads `play_summary`, so keep this order.

**4. Dashboard extract**

```bash
python dashboard/build_extract.py
```

This writes `dashboard/extract/`. Change the game or plays with `--game` and `--plays`, or read
a local copy of the data with `--base`.

## Dashboard

- **Play page:** pick one of the five plays, then watch the film clip and the 2D field
  side by side. The film drives the field through play, pause and seeking. Choose a camera view
  (follow the ball, around the line, whole field) and a field theme (broadcast or simple). Live
  tiles show the fastest player and the farthest run, and you can click a dot to follow one
  player. The game leaderboard (yards run after the snap) updates before and after each play.
- **Game page:** a race for the most yards run over every play of the game, plus the final
  leaderboard.
- **Report page:** the project report (`report.qmd`): introduction, data and methods, results,
  future work, code availability and references.

Preview it locally from the repo root:

```bash
quarto preview
```

Add `?synthetic` to the URL to use the made-up plays in `dashboard/dev/synthetic.js`. Run the JS
tests with `node dashboard/dev/test_play_stats.mjs` and `node dashboard/dev/test_views.mjs`.

**Publishing:** every push to `main` runs `.github/workflows/publish.yml`, which renders the site
with Quarto 1.7.32 and deploys `_site/` to GitHub Pages. This needs one-time setup: Settings → Pages →
Source: "GitHub Actions".
