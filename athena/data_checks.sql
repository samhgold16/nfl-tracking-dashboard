-- Checks after creating the tables

-- 1. Row counts: expect 145,354,748 / 2,023 / 178,450 / 5,235
SELECT (SELECT count(*) FROM tracking) AS tracking_rows,
       (SELECT count(*) FROM games)    AS games,
       (SELECT count(*) FROM plays)    AS plays,
       (SELECT count(*) FROM players)  AS players;

-- 2. Rows per season: every season 2018-2025 should appear; a missing season means the
--    partition template doesn't match the folder names.
SELECT season, count(*) AS rows, count(DISTINCT game_id) AS games
FROM tracking
GROUP BY season
ORDER BY season;

-- 3. Types read cleanly: ts should look like 2022-10-16 17:..., jersey_number a small number,
--    x and y in yards. (One game: 2022 week 6, BUF @ KC.)
SELECT game_id, play_id, nfl_id, frame_id, ts, x, y, s, event, team, jersey_number, play_direction
FROM tracking
WHERE season = 2022 AND week = 6 AND game_id = 2022101610 AND event = 'ball_snap'
LIMIT 5;

-- 4. Storage efficiency (compare "Data scanned").
-- 4a. One column over the whole table: Parquet reads only the dis column.
SELECT round(sum(CAST(dis AS double))) AS total_yards FROM tracking;

-- 4b. One game WITHOUT the partition filter: expect 533,071 rows.
SELECT count(*) AS game_rows, round(sum(CAST(dis AS double))) AS yards
FROM tracking
WHERE game_id = 2022101610;

-- 4c. The same game WITH the partition filter: same answer, only one week's folder is read.
SELECT count(*) AS game_rows, round(sum(CAST(dis AS double))) AS yards
FROM tracking
WHERE season = 2022 AND week = 6 AND game_id = 2022101610;

-- 4b and 4c scan the same bytes: the files are sorted by game_id
-- 4d. Every tackle in the table: reads the event column of every file.
SELECT count(*) AS tackle_rows FROM tracking WHERE event = 'tackle';

-- 4e. Tackles in one week: only the season=2022/week=6 folder is read.
SELECT count(*) AS tackle_rows FROM tracking WHERE season = 2022 AND week = 6 AND event = 'tackle';

-- 5. BUF @ KC leaders (same logic as eda_clean.ipynb, in Athena's SQL dialect).
WITH game AS (
  SELECT * FROM tracking
  WHERE season = 2022 AND week = 6 AND game_id = 2022101610
),
snap AS (
  SELECT play_id, min(frame_id) AS snap_frame
  FROM game WHERE event = 'ball_snap'
  GROUP BY play_id
),
after_snap AS (
  SELECT g.*
  FROM game g JOIN snap ON g.play_id = snap.play_id
  WHERE g.frame_id >= snap.snap_frame AND NOT g.is_ball
)
SELECT p.display_name AS player, p.position, a.team,
       count(DISTINCT a.play_id)                                    AS plays,
       round(sum(CAST(a.dis AS double)))                            AS yards_after_snap,
       round(max(CAST(a.s AS double)) FILTER (WHERE a.s < 12) * 2.045, 1) AS top_mph,
       max_by(a.play_id, a.s) FILTER (WHERE a.s < 12)               AS top_speed_play
FROM after_snap a JOIN players p ON p.nfl_id = a.nfl_id
GROUP BY p.display_name, p.position, a.team
ORDER BY yards_after_snap DESC
LIMIT 10;

-- 6. player_play 
-- 6a. Rows per season: the same numbers build_player_play.py printed.
SELECT season, count(*) AS player_plays FROM player_play GROUP BY season ORDER BY season;

-- 6b. BUF @ KC from the summary table: expect the same top 10 as check 5, scanning a few KB
--     instead of the tracking rows.
SELECT p.display_name AS player, pp.team,
       count(pp.yards_after_snap)                        AS plays,
       round(sum(pp.yards_after_snap))                   AS yards_after_snap,
       round(max(pp.top_speed) * 2.045, 1)               AS top_mph
FROM player_play pp JOIN players p ON p.nfl_id = pp.nfl_id
WHERE pp.season = 2022 AND pp.game_id = 2022101610
GROUP BY p.display_name, pp.team
ORDER BY yards_after_snap DESC
LIMIT 10;

-- 7. game_running 
-- 7a. BUF @ KC standings after the game's last play: expect the same top 10 as checks 5 and 6b.
SELECT g.rank_yards, p.display_name AS player, g.team, g.plays_so_far,
       round(g.yards_so_far) AS yards_so_far, round(g.top_speed_so_far * 2.045, 1) AS top_mph
FROM game_running g JOIN players p ON p.nfl_id = g.nfl_id
WHERE g.season = 2022 AND g.game_id = 2022101610
  AND g.play_index = (SELECT max(play_index) FROM game_running
                      WHERE season = 2022 AND game_id = 2022101610)
ORDER BY g.rank_yards
LIMIT 10;

-- 7b. The dashboard's query: standings after one play (here the 60th of the game).
SELECT g.rank_yards, p.display_name AS player, g.team, round(g.yards_so_far) AS yards_so_far,
       g.on_field
FROM game_running g JOIN players p ON p.nfl_id = g.nfl_id
WHERE g.season = 2022 AND g.game_id = 2022101610 AND g.play_index = 60
ORDER BY g.rank_yards
LIMIT 10;

-- 8. play_summary 
-- 8a. How well nflverse's line of scrimmage matches the football at the snap, per source.
SELECT source, count(*) AS plays, count(los_gap) AS checked,
       round(100.0 * count_if(abs(los_gap) <= 1) / count(los_gap), 1) AS pct_within_1yd,
       round(100.0 * count_if(abs(los_gap) <= 2) / count(los_gap), 1) AS pct_within_2yd,
       round(approx_percentile(abs(los_gap), 0.5), 2) AS median_gap
FROM play_summary
GROUP BY source
ORDER BY source;

-- 8b. BUF @ KC, first 10 plays: the lines the renderer will draw, and the fastest player.
SELECT s.play_id, s.posteam, s.down, s.ydstogo, s.play_direction, s.los_x, s.line_to_gain_x,
       round(s.ball_x_at_snap, 2) AS ball_x, p.display_name AS fastest,
       round(s.fastest_speed * 2.045, 1) AS fastest_mph
FROM play_summary s LEFT JOIN players p ON p.nfl_id = s.fastest_nfl_id
WHERE s.season = 2022 AND s.game_id = 2022101610
ORDER BY s.play_id
LIMIT 10;
