"""
Build analytics/game_running (2022): every player's running totals after every play of a game.
"""
import time

from pyspark.sql import Window
from pyspark.sql import functions as F

from spark_common import ANALYTICS, CLEAN, get_spark

# complete data
SEASON = 2022              
OUT = f"{ANALYTICS}/game_running"
ROW_GROUP_BYTES = 1024 * 1024  


def game_timeline(player_play, plays):
    """Every tracked play of each game, numbered 1..n in game order (nflverse order_sequence)."""
    in_order = Window.partitionBy("game_id").orderBy("order_sequence", "play_id")
    return (
        player_play.select("season", "week", "game_id", "play_id").distinct()
        .join(plays, ["game_id", "play_id"])        
        .withColumn("play_index", F.row_number().over(in_order))
    )


def player_grid(player_play, timeline):
    """Every player of a game x every play of that game, so each player has a row after every
    play, including plays he sat out (his totals carry forward). ~45 players x ~120 plays."""
    roster = player_play.groupBy("game_id", "nfl_id").agg(F.max("team").alias("team"))
    return roster.join(timeline, "game_id")


def main():
    t_start = time.perf_counter()
    spark = get_spark("build_game_running")

    # Only the 2022 folder of player_play is read (partition pruning). cache()
    player_play = (
        spark.read.parquet(f"{ANALYTICS}/player_play/")
        .where(F.col("season") == SEASON)
        .cache()
    )
    plays = (
        spark.read.parquet(f"{CLEAN}/plays/")
        .where(F.col("order_sequence").isNotNull())
        .select("game_id", F.col("play_id").cast("int").alias("play_id"), "order_sequence")
    )

    # This play's numbers, where the player was on the field (on_field marks the match)
    this_play = player_play.select(
        "game_id", "play_id", "nfl_id",
        F.col("yards_after_snap").alias("yards_this_play"),
        F.col("top_speed").alias("top_speed_this_play"),
        F.lit(True).alias("on_field"),
    )
    rows = (
        player_grid(player_play, game_timeline(player_play, plays))
        .join(this_play, ["game_id", "play_id", "nfl_id"], "left")
        .withColumn("on_field", F.coalesce("on_field", F.lit(False)))
    )

    # Running totals: for each player in a game, everything from his first play up to this one
    so_far = (
        Window.partitionBy("game_id", "nfl_id")
        .orderBy("play_index")
        .rowsBetween(Window.unboundedPreceding, Window.currentRow)
    )
    running = (
        rows.withColumn("appeared", F.max(F.col("on_field").cast("int")).over(so_far))
        .withColumn("plays_so_far", F.count("yards_this_play").over(so_far))
        .withColumn("yards_so_far", F.coalesce(F.sum("yards_this_play").over(so_far), F.lit(0.0)))
        .withColumn("top_speed_so_far", F.max("top_speed_this_play").over(so_far))
        .withColumn("top_speed_play", F.max_by("play_id", "top_speed_this_play").over(so_far))
        .where(F.col("appeared") == 1)            # no rows before a player's first play
    )

    # Standings after each play: rank every player who has appeared, by yards so far
    standings = Window.partitionBy("game_id", "play_index").orderBy(F.desc("yards_so_far"))
    game_running = running.withColumn("rank_yards", F.rank().over(standings)).select(
        "season", "week", "game_id", "play_index", "play_id", "nfl_id", "team", "on_field",
        "yards_this_play", "top_speed_this_play", "plays_so_far", "yards_so_far",
        "top_speed_so_far", "top_speed_play", "rank_yards",
    )

    # The write is the action. Same layout as player_play; overwrite replaces only analytics/game_running/.
    t_job = time.perf_counter()
    (
        game_running.repartition("season")
        .sortWithinPartitions("game_id", "play_index", "rank_yards")
        .write.mode("overwrite")
        .partitionBy("season")
        .option("compression", "zstd")
        .option("parquet.block.size", ROW_GROUP_BYTES)
        .parquet(OUT)
    )
    t_written = time.perf_counter()
    print(f"Wrote {OUT} in {t_written - t_job:.1f} s", flush=True)

    result = spark.read.parquet(OUT)
    n_rows = result.count()
    n_games = result.select("game_id").distinct().count()
    n_plays = result.select("game_id", "play_id").distinct().count()
    print(f"  {n_rows:,} rows · {n_games} games · {n_plays:,} plays")
    print(f"Job time (write only): {t_written - t_job:.1f} s")
    print(f"Total time incl. startup: {time.perf_counter() - t_start:.1f} s")
    spark.stop()


if __name__ == "__main__":
    main()
