"""
Build analytics/player_play: one row per (game, play, player) for every full-field play.
"""
import time

from pyspark.sql import functions as F

from spark_common import ANALYTICS, CLEAN, MAX_ACCEL, MAX_SPEED, get_spark

OUT = f"{ANALYTICS}/player_play"
ROW_GROUP_BYTES = 1024 * 1024  # ~1 MB blocks inside each file, so readers can skip by game_id


def snap_frames(tracking):
    """First ball_snap frame of each play. Plays without a snap (e.g. kickoffs) get no row."""
    return (
        tracking.where(F.col("event") == "ball_snap")
        .groupBy("game_id", "play_id")
        .agg(F.min("frame_id").alias("snap_frame"))
    )


def summarize(rows):
    """One row per player per play. Columns that need the snap are null when there is none."""
    after = F.col("frame_id") >= F.col("snap_frame")     # null (not true) when snap_frame is null
    before = F.col("frame_id") < F.col("snap_frame")
    valid_speed = after & (F.col("s") < MAX_SPEED)
    valid_accel = valid_speed & (F.col("a") < MAX_ACCEL)   # speed AND acceleration believable
    dis = F.col("dis").cast("double")

    return (
        rows.groupBy("season", "week", "source", "game_id", "play_id", "nfl_id", "snap_frame")
        .agg(
            F.max("team").alias("team"),                    # the same on every row of a play
            F.max("jersey_number").alias("jersey_number"),
            F.count("*").alias("n_frames"),
            F.sum(F.when(before, dis)).alias("yards_before_snap"),
            F.sum(F.when(after, dis)).alias("yards_after_snap"),
            F.max(F.when(valid_speed, F.col("s"))).alias("top_speed"),
            F.max_by("frame_id", F.when(valid_speed, F.col("s"))).alias("top_speed_frame"),
            F.max(F.when(valid_accel, F.col("a"))).alias("max_accel"),
        )
    )


def main():
    t_start = time.perf_counter()
    spark = get_spark("build_player_play")

    # Full-field data exists only in 2018-2022, so the season filter skips the 2023-2025 folders entirely
    tracking = (
        spark.read.parquet(f"{CLEAN}/tracking/")
        .where((F.col("season") <= 2022) & (F.col("tier") == "full_field"))
    )
    players_only = tracking.where(~F.col("is_ball"))

    snaps = snap_frames(tracking)
    rows = players_only.join(F.broadcast(snaps), ["game_id", "play_id"], "left")

    # is_posteam: the player's team is the possession team in nflverse. On kickoffs and punts
    # nflverse's posteam is not "the offense" in the usual sense
    plays = spark.read.parquet(f"{CLEAN}/plays/").select(
        "game_id", F.col("play_id").cast("int").alias("play_id"), "posteam"
    )
    player_play = (
        summarize(rows)
        .join(F.broadcast(plays), ["game_id", "play_id"], "left")
        .withColumn("is_posteam", F.col("team") == F.col("posteam"))
        .select(
            "season", "week", "source", "game_id", "play_id", "nfl_id", "team",
            "jersey_number", "is_posteam", "n_frames", "snap_frame", "yards_before_snap",
            "yards_after_snap", "top_speed", "top_speed_frame", "max_accel",
        )
    )

    t_job = time.perf_counter()
    (
        player_play.repartition("season")
        .sortWithinPartitions("game_id", "play_id", "nfl_id")
        .write.mode("overwrite")
        .partitionBy("season")
        .option("compression", "zstd")
        .option("parquet.block.size", ROW_GROUP_BYTES)
        .parquet(OUT)
    )
    t_written = time.perf_counter()
    print(f"Wrote {OUT} in {t_written - t_job:.1f} s", flush=True)

    # Read the result back: row counts come from the Parquet footers, so this is quick
    per_season = spark.read.parquet(OUT).groupBy("season").count().orderBy("season").collect()
    for r in per_season:
        print(f"  season {r['season']}: {r['count']:,} player-plays")
    print(f"  total: {sum(r['count'] for r in per_season):,}")
    print(f"Job time (write only): {t_written - t_job:.1f} s")
    print(f"Total time incl. startup: {time.perf_counter() - t_start:.1f} s")
    spark.stop()


if __name__ == "__main__":
    main()
