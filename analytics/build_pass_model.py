"""
MLlib: predict pass or run from the pre-snap picture, and write the predictions to analytics/.
"""
import time

from pyspark.ml import Pipeline
from pyspark.ml.classification import RandomForestClassifier
from pyspark.ml.evaluation import BinaryClassificationEvaluator, MulticlassClassificationEvaluator
from pyspark.ml.feature import VectorAssembler
from pyspark.ml.functions import vector_to_array
from pyspark.sql import functions as F

from spark_common import ANALYTICS, CLEAN, get_spark

OUT = f"{ANALYTICS}/pass_predictions"
# train and test on 2022 only - cuz of passing split
SEASONS = [2022]          
# the dashboard's game (BUF @ KC): always in the test set 
DEMO_GAME = 2022101610    
TEST_SHARE = 20       
SEED = 6000

SITUATION = ["down", "ydstogo", "yardline_100", "qtr", "game_seconds_remaining"]
ALIGNMENT = ["qb_depth", "back_depth", "n_backs", "n_te", "n_wide", "offense_width",
             "box_defenders", "deep_defenders"]
BACKS = ["RB", "FB", "HB"]


def play_context(spark):
    """One row per pass or run play of SEASONS: label, situation, snap frame and the line of scrimmage."""
    summary = (
        spark.read.parquet(f"{ANALYTICS}/play_summary/")
        .where(F.col("season").isin(SEASONS) & F.col("play_type").isin("pass", "run")
               & F.col("snap_frame").isNotNull() & F.col("los_x").isNotNull())
        .select("season", "week", "game_id", "play_id", "posteam", "play_type", "down",
                "ydstogo", "yardline_100", "play_direction", "snap_frame", "los_x")
    )
    clock = spark.read.parquet(f"{CLEAN}/plays/").select(
        "game_id", F.col("play_id").cast("int").alias("play_id"), "qtr", "game_seconds_remaining"
    )
    return (
        summary.join(clock, ["game_id", "play_id"])
        .withColumn("label", (F.col("play_type") == "pass").cast("double"))
    )


def snap_rows(spark, context):
    """Every tracked row (players and the ball) on each play's snap frame."""
    tracking = (
        spark.read.parquet(f"{CLEAN}/tracking/")
        .where(F.col("season").isin(SEASONS) & (F.col("tier") == "full_field"))
        .select("game_id", "play_id", "frame_id", "nfl_id", "team", "x", "y", "is_ball")
    )
    # The context is small (one row per play), so it is broadcast to every executor
    snaps = context.select("game_id", "play_id", "snap_frame", "posteam", "play_direction", "los_x")
    return (
        tracking.join(F.broadcast(snaps), ["game_id", "play_id"])
        .where(F.col("frame_id") == F.col("snap_frame"))
    )


def alignment(spark, at_snap):
    """The alignment features of each play, from its snap frame. Distances in yards:
    depth = how far behind the line of scrimmage (offense side positive, defense side negative),
    lateral = how far across the field from the football."""
    ball_y = at_snap.where("is_ball").groupBy("game_id", "play_id").agg(F.first("y").alias("ball_y"))
    positions = spark.read.parquet(f"{CLEAN}/players/").select("nfl_id", "position")
    toward = F.when(F.col("play_direction") == "right", 1.0).otherwise(-1.0)
    people = (
        at_snap.where(~F.col("is_ball"))
        .join(ball_y, ["game_id", "play_id"])
        .join(F.broadcast(positions), "nfl_id", "left")
        .withColumn("offense", F.col("team") == F.col("posteam"))
        .withColumn("depth", (F.col("los_x") - F.col("x")) * toward)
        .withColumn("lateral", F.abs(F.col("y") - F.col("ball_y")))
    )
    off, de, pos = F.col("offense"), ~F.col("offense"), F.col("position")
    depth, lateral = F.col("depth"), F.col("lateral")
    count = lambda cond: F.sum(F.when(cond, 1).otherwise(0))
    return people.groupBy("game_id", "play_id").agg(
        F.count("*").alias("n_players"),
        F.max(F.when(off & (pos == "QB"), depth)).alias("qb_depth"),          # shotgun ~5, under center ~1
        F.max(F.when(off & pos.isin(BACKS), depth)).alias("back_depth"),
        count(off & pos.isin(BACKS)).alias("n_backs"),
        count(off & (pos == "TE")).alias("n_te"),
        count(off & (lateral > 8)).alias("n_wide"),                           # split out wide
        F.max(F.when(off, lateral)).alias("offense_width"),
        count(de & (depth >= -7) & (lateral <= 6)).alias("box_defenders"),    # near the ball, within 7 yd
        count(de & (depth <= -10)).alias("deep_defenders"),                   # 10+ yd off the ball
    )


def model(features):
    """VectorAssembler -> RandomForestClassifier, the same shape as any pyspark.ml Pipeline."""
    return Pipeline(stages=[
        VectorAssembler(inputCols=features, outputCol="features"),
        RandomForestClassifier(labelCol="label", featuresCol="features",
                               numTrees=100, maxDepth=8, seed=SEED),
    ])


def scores(predictions):
    auc = BinaryClassificationEvaluator(labelCol="label", metricName="areaUnderROC").evaluate(predictions)
    acc = MulticlassClassificationEvaluator(labelCol="label", metricName="accuracy").evaluate(predictions)
    return auc, acc


def main():
    t_start = time.perf_counter()
    spark = get_spark("build_pass_model")

    # Why 2022 only: the pass share of the full-field seasons with every kind of play tracked
    print("Pass share of pass/run plays by season (play_summary):")
    for r in (
        spark.read.parquet(f"{ANALYTICS}/play_summary/")
        .where(F.col("season").isin(2021, 2022) & F.col("play_type").isin("pass", "run"))
        .groupBy("season")
        .agg(F.count("*").alias("plays"), F.avg((F.col("play_type") == "pass").cast("double")).alias("pass"))
        .orderBy("season").collect()
    ):
        print(f"  {r['season']}: {r['plays']:,} plays, {r['pass']:.1%} passes")

    context = play_context(spark).cache()
    at_snap = snap_rows(spark, context)
    data = (
        context.join(alignment(spark, at_snap), ["game_id", "play_id"])
        .where(F.col("n_players") >= 20)                               # (nearly) everyone tracked
        .fillna(0, subset=["qb_depth", "back_depth"])                  # no QB / no back in the formation
        .dropna(subset=SITUATION + ALIGNMENT)
        # Random but reproducible split by game: a hash of the game id picks ~TEST_SHARE% of games
        .withColumn("split", F.when((F.col("game_id") == DEMO_GAME)
                                    | (F.abs(F.hash("game_id", F.lit(SEED))) % 100 < TEST_SHARE),
                                    "test").otherwise("train"))
        .cache()
    )
    train = data.where(F.col("split") == "train")
    test = data.where(F.col("split") == "test")
    n_train, n_test = train.count(), test.count()
    games = data.groupBy("split").agg(F.countDistinct("game_id").alias("games")).collect()
    print(f"Plays: {n_train:,} train, {n_test:,} test · games: "
          + ", ".join(f"{r['split']} {r['games']}" for r in games), flush=True)
    pass_share = test.agg(F.avg("label")).first()[0]
    print(f"Test plays that are passes: {pass_share:.1%} (always guessing 'pass' scores this)")

    # Two models: situation only, then situation + the alignment at the snap
    t_fit = time.perf_counter()
    base = model(SITUATION).fit(train)
    full = model(SITUATION + ALIGNMENT).fit(train)
    print(f"Fit both models in {time.perf_counter() - t_fit:.1f} s")
    for name, m in [("situation only", base), ("situation + alignment", full)]:
        auc, acc = scores(m.transform(test))
        print(f"  {name:<22} AUC {auc:.3f} · accuracy {acc:.1%}")

    print("Feature importance (situation + alignment):")
    importances = full.stages[-1].featureImportances.toArray()
    for name, value in sorted(zip(SITUATION + ALIGNMENT, importances), key=lambda p: -p[1]):
        print(f"  {name:<22} {value:.3f}")

    # Predictions for the test plays: P(pass) is the second entry of the probability vector
    predictions = (
        full.transform(test)
        .withColumn("prob_pass", vector_to_array("probability")[1])
        .select("season", "week", "game_id", "play_id", "play_type", "label",
                F.round("prob_pass", 4).alias("prob_pass"), "prediction")
    )
    predictions.coalesce(1).write.mode("overwrite").parquet(OUT)   # small: one file
    print(f"Wrote {OUT}")

    demo = spark.read.parquet(OUT).where(F.col("game_id") == DEMO_GAME)
    right = demo.where(F.col("prediction") == F.col("label")).count()
    print(f"Dashboard game {DEMO_GAME}: {right} of {demo.count()} plays predicted correctly")
    demo.where(F.col("play_id").isin(79, 251, 675, 1182, 2208)).orderBy("play_id").show()
    print(f"Total time incl. startup: {time.perf_counter() - t_start:.1f} s")
    spark.stop()


if __name__ == "__main__":
    main()
