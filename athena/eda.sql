-- query 1
CREATE DATABASE IF NOT EXISTS nfl_tracking
COMMENT 'NFL tracking: clean layer (clean/) and analytics tables (analytics/)';

-- query 2
-- The clean tracking table: one row per (game, play, player or ball, frame), 145,354,748 rows.
-- Written by data_process/scripts/build_clean_data.py as Parquet under
--   s3://sam-final-project-6000/clean/tracking/season=YYYY/week=W/

CREATE EXTERNAL TABLE IF NOT EXISTS nfl_tracking.tracking (
  season_type     string     COMMENT 'PRE / REG / POST',
  game_id         bigint     COMMENT 'YYYYMMDDNN; = nflverse old_game_id',
  play_id         int,
  nfl_id          int        COMMENT 'NULL for the football',
  frame_id        int        COMMENT '0.1 s frames',
  ts              timestamp,
  x               float      COMMENT 'raw field coordinates, yards (0-120)',
  y               float      COMMENT 'yards (0-53.33)',
  s               float      COMMENT 'speed, yd/s',
  a               float      COMMENT 'acceleration, yd/s^2',
  dis             float      COMMENT 'yards moved since the previous frame',
  o               float      COMMENT 'orientation, degrees',
  dir             float      COMMENT 'direction of motion, degrees',
  x_std           float      COMMENT 'offense always moves toward +x; NULL for ex7',
  y_std           float,
  o_std           float,
  dir_std         float,
  event           string     COMMENT 'ball_snap, pass_forward, tackle, ...',
  team            string     COMMENT 'team abbreviation; NULL for the football and ex7',
  jersey_number   smallint,
  play_direction  string     COMMENT 'left / right; NULL for ex7',
  is_ball         boolean,
  source          string     COMMENT 'raw folder: ex2, ex3, ex5, ex6, ex7',
  tier            string     COMMENT 'full_field / partial_field / players_only'
)
PARTITIONED BY (season int, week int)
STORED AS PARQUET
LOCATION 's3://sam-final-project-6000/clean/tracking/'
TBLPROPERTIES (
  'projection.enabled'        = 'true',
  'projection.season.type'    = 'integer',
  'projection.season.range'   = '2018,2025',
  'projection.week.type'      = 'integer',
  'projection.week.range'     = '0,22',
  'storage.location.template' = 's3://sam-final-project-6000/clean/tracking/season=${season}/week=${week}/'
);

--queries 3-5
-- One row per tracked game (2,023 rows)
CREATE EXTERNAL TABLE IF NOT EXISTS nfl_tracking.games (
  game_id        bigint,
  season         int,
  week           int            COMMENT 'preseason = 0',
  season_type    string         COMMENT 'PRE / REG / POST',
  game_type      string         COMMENT 'nflverse: REG, WC, DIV, CON, SB; NULL for preseason',
  gameday        string         COMMENT 'YYYY-MM-DD',
  home_team      string,
  away_team      string,
  home_score     int,
  away_score     int,
  sources        array<string>  COMMENT 'raw folders this game was tracked in',
  tracked_plays  bigint
)
STORED AS PARQUET
LOCATION 's3://sam-final-project-6000/clean/games/';

-- One row per tracked play, with nflverse play-by-play context (178,450 rows)
-- The nflverse columns (qtr .. yards_gained) are numbers stored as double in nflverse.
CREATE EXTERNAL TABLE IF NOT EXISTS nfl_tracking.plays (
  game_id                 bigint,
  play_id                 bigint,
  source                  string,
  tier                    string,
  n_players               bigint   COMMENT 'tracked players, not counting the ball',
  has_ball                boolean,
  qtr                     double,
  down                    double,
  ydstogo                 double,
  yardline_100            double   COMMENT 'yards from the opponent end zone',
  game_seconds_remaining  double,
  order_sequence          double   COMMENT 'play order within the game',
  play_type               string,
  posteam                 string   COMMENT 'offense',
  defteam                 string,
  yards_gained            double,
  description             string   COMMENT 'nflverse play description (the text component)'
)
STORED AS PARQUET
LOCATION 's3://sam-final-project-6000/clean/plays/';

-- One row per tracked player id (5,235 rows)
CREATE EXTERNAL TABLE IF NOT EXISTS nfl_tracking.players (
  nfl_id        int,
  display_name  string,
  position      string,
  gsis_id       string         COMMENT 'id used by nflverse play-by-play columns',
  id_scheme     string         COMMENT 'nfl_id | legacy_2018',
  sources       array<string>
)
STORED AS PARQUET
LOCATION 's3://sam-final-project-6000/clean/players/';

-- query 6
CREATE EXTERNAL TABLE IF NOT EXISTS nfl_tracking.player_play (
  week              int,
  source            string,
  game_id           bigint,
  play_id           int,
  nfl_id            int,
  team              string,
  jersey_number     smallint,
  is_posteam        boolean,
  n_frames          bigint,
  snap_frame        int,
  yards_before_snap double,
  yards_after_snap  double,
  top_speed         float,
  top_speed_frame   int,
  max_accel         float
)
COMMENT 'Per player per play: frames, yards before/after the snap, top speed (yd/s, < 12), peak acceleration (yd/s2, < 10)'
PARTITIONED BY (season int)
STORED AS PARQUET
LOCATION 's3://sam-final-project-6000/analytics/player_play/'
TBLPROPERTIES (
  'projection.enabled'         = 'true',
  'projection.season.type'     = 'integer',
  'projection.season.range'    = '2018,2022',
  'storage.location.template'  = 's3://sam-final-project-6000/analytics/player_play/season=${season}/'
);

-- query 7
-- analytics.game_running: each player's running totals after every play of a game (2022),
CREATE EXTERNAL TABLE IF NOT EXISTS nfl_tracking.game_running (
  week                int,
  game_id             bigint,
  play_index          int,
  play_id             int,
  nfl_id              int,
  team                string,
  on_field            boolean,
  yards_this_play     double,
  top_speed_this_play float,
  plays_so_far        bigint,
  yards_so_far        double,
  top_speed_so_far    float,
  top_speed_play      int,
  rank_yards          int
)
COMMENT 'Per player after each play of a game (in game order): yards, plays and top speed so far, rank by yards'
PARTITIONED BY (season int)
STORED AS PARQUET
LOCATION 's3://sam-final-project-6000/analytics/game_running/'
TBLPROPERTIES (
  'projection.enabled'         = 'true',
  'projection.season.type'     = 'integer',
  'projection.season.range'    = '2022,2022',
  'storage.location.template'  = 's3://sam-final-project-6000/analytics/game_running/season=${season}/'
);

-- query 8
CREATE EXTERNAL TABLE IF NOT EXISTS nfl_tracking.play_summary (
  week            int,
  source          string,
  game_id         bigint,
  play_id         int,
  posteam         string,
  play_type       string,
  down            double,
  ydstogo         double,
  yardline_100    double,
  play_direction  string,
  snap_frame      int,
  los_x           double,
  line_to_gain_x  double,
  ball_x_at_snap  float,
  los_gap         double,
  n_players       bigint,
  fastest_nfl_id  int,
  fastest_speed   float,
  farthest_nfl_id int,
  farthest_yards  double
)
COMMENT 'Per play: line of scrimmage and line to gain in field x, football x at the snap, fastest and farthest player'
PARTITIONED BY (season int)
STORED AS PARQUET
LOCATION 's3://sam-final-project-6000/analytics/play_summary/'
TBLPROPERTIES (
  'projection.enabled'         = 'true',
  'projection.season.type'     = 'integer',
  'projection.season.range'    = '2018,2022',
  'storage.location.template'  = 's3://sam-final-project-6000/analytics/play_summary/season=${season}/'
);