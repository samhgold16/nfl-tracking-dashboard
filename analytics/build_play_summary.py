"""
Build analytics/play_summary: one row per full-field play.
"""
import time

from pyspark.sql import functions as F

from spark_common import ANALYTICS, CLEAN, get_spark

OUT = f"{ANALYTICS}/play_summary"
# same layout as the other analytics tables
ROW_GROUP_BYTES = 1024 * 1024 


def snap_info(tracking):
    """Per play, from the rows of its first snap frame: the frame, the direction the offense
    moves, and the football's x. Plays without a snap (kickoffs) get no row."""
    at_snap = tracking.where(F.col("event") == "ball_snap")
    ball = F.col("is_ball")
    return at_snap.groupBy("game_id", "play_id").agg(
        F.min("frame_id").alias("snap_frame"),
        F.max("play_direction").alias("play_direction"),
        # x of the football on the earliest snap frame (non-ball rows have a null ordering,
        # which min_by skips)
        F.min_by(F.when(ball, F.col("x")), F.when(ball, F.col("frame_id"))).alias("ball_x_at_snap"),
    )


def play_leaders(player_play):
    """Per play: the fastest player (top speed after the snap) and the one who ran farthest."""
    return player_play.groupBy("game_id", "play_id").agg(
        F.count("*").alias("n_players"),
        F.max_by("nfl_id", "top_speed").alias("fastest_nfl_id"),
        F.max("top_speed").alias("fastest_speed"),
        F.max_by("nfl_id", "yards_after_snap").alias("farthest_nfl_id"),
        F.max("yards_after_snap").alias("farthest_yards"),
    )


def main():
    t_start = time.perf_counter()
    spark = get_spark("build_play_summary")

    player_play = spark.read.parquet(f"{ANALYTICS}/player_play/")
    plays = spark.read.parquet(f"{CLEAN}/plays/").select(
        "game_id", F.col("play_id").cast("int").alias("play_id"),
        "posteam", "play_type", "down", "ydstogo", "yardline_100",
    )
    # Same input as player_play: full-field seasons only (partition pruning on season)
    tracking = (
        spark.read.parquet(f"{CLEAN}/tracking/")
        .where((F.col("season") <= 2022) & (F.col("tier") == "full_field"))
    )

    # The plays of player_play are exactly the full-field plays
    play_keys = player_play.select("season", "week", "source", "game_id", "play_id").distinct()

    # Field x of the lines. The field runs x = 0..120 with end zones at 0-10 and 110-120;
    right = F.col("play_direction") == "right"
    los_x = F.when(right, 110 - F.col("yardline_100")).otherwise(10 + F.col("yardline_100"))
    to_gain_x = F.when(right, F.col("los_x") + F.col("ydstogo")).otherwise(F.col("los_x") - F.col("ydstogo"))

    play_summary = (
        play_keys
        .join(F.broadcast(plays), ["game_id", "play_id"], "left")
        .join(snap_info(tracking), ["game_id", "play_id"], "left")
        .join(play_leaders(player_play), ["game_id", "play_id"], "left")
        # null when the direction or the yard line is unknown (no snap, or no nflverse match)
        .withColumn("los_x", F.when(F.col("play_direction").isNotNull(), los_x))
        .withColumn("line_to_gain_x", to_gain_x)
        # The check: how far the football sat from nflverse's line of scrimmage at the snap
        .withColumn("los_gap", F.col("ball_x_at_snap") - F.col("los_x"))
        .select(
            "season", "week", "source", "game_id", "play_id", "posteam", "play_type", "down",
            "ydstogo", "yardline_100", "play_direction", "snap_frame", "los_x",
            "line_to_gain_x", "ball_x_at_snap", "los_gap", "n_players", "fastest_nfl_id",
            "fastest_speed", "farthest_nfl_id", "farthest_yards",
        )
    )

    t_job = time.perf_counter()
    (
        play_summary.repartition("season")
        .sortWithinPartitions("game_id", "play_id")
        .write.mode("overwrite")
        .partitionBy("season")
        .option("compression", "zstd")
        .option("parquet.block.size", ROW_GROUP_BYTES)
        .parquet(OUT)
    )
    t_written = time.perf_counter()
    print(f"Wrote {OUT} in {t_written - t_job:.1f} s", flush=True)

    per_season = spark.read.parquet(OUT).groupBy("season").count().orderBy("season").collect()
    for r in per_season:
        print(f"  season {r['season']}: {r['count']:,} plays")
    print(f"  total: {sum(r['count'] for r in per_season):,}")
    print(f"Job time (write only): {t_written - t_job:.1f} s")
    print(f"Total time incl. startup: {time.perf_counter() - t_start:.1f} s")
    spark.stop()


if __name__ == "__main__":
    main()
