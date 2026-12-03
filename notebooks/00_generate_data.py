# Databricks notebook source
# MAGIC %md
# MAGIC # Generate the workshop data (dbldatagen)
# MAGIC
# MAGIC Creates three synthetic tables in `<catalog>.<schema>`:
# MAGIC
# MAGIC | Table | Grain | Rows |
# MAGIC | --- | --- | --- |
# MAGIC | `wafer_splits` | lot × wafer | ~1.5k |
# MAGIC | `param_measurements` | site × parameter | ~3M |
# MAGIC | `die_results` | die | ~0.7M |
# MAGIC
# MAGIC **Stories baked in:**
# MAGIC - `EXP-02`: `VTN` and `IDSAT_N` shift in the experiment split, so the equivalence test fails.
# MAGIC - Bogus values: ~0.5% of rows hold the values `remove_bogus` drops.
# MAGIC - `LEAK_N` is lognormal.
# MAGIC - Tool `TST3` makes `RSH_POLY` outliers in the experiment split.
# MAGIC - Product `RF-C33` has an edge-die failure ring.
# MAGIC - Bin 4 dominates failures in `FAB2`.
# MAGIC
# MAGIC Run it on **serverless**. It takes a few minutes, and you need `CREATE SCHEMA` on the catalog.

# COMMAND ----------

# MAGIC %pip install dbldatagen pyyaml

# COMMAND ----------

dbutils.library.restartPython()  # noqa: F821

# COMMAND ----------

import os
import sys

import dbldatagen as dg
from pyspark.sql import functions as F

sys.path.append(os.path.abspath("../src/yield_app"))
from settings import clean_username  # noqa: E402

dbutils.widgets.text("catalog", "1dp_mfg_sbx")  # noqa: F821
dbutils.widgets.text("schema", "")  # noqa: F821  -- empty = your cleaned username
catalog = dbutils.widgets.get("catalog")  # noqa: F821
schema = dbutils.widgets.get("schema") or clean_username(  # noqa: F821
    spark.sql("SELECT current_user()").first()[0]  # noqa: F821
)
target = f"`{catalog}`.`{schema}`"  # the catalog starts with a digit, so always quote
spark.sql(f"CREATE SCHEMA IF NOT EXISTS {target}")  # noqa: F821
print("Writing to", target)

# COMMAND ----------

# Sizes and parameters. Smaller numbers = faster generation and a faster split analysis.
N_LOTS, WAFERS, SITES = 60, 25, 100  # 6 experiments x 10 lots
GRID = 25  # die grid per wafer (masked to a circle)
PARAMS = [  # name, mean, sd   (LEAK_N is lognormal: mean/sd of log)
    ("VTN", 0.45, 0.02), ("VTP", -0.42, 0.02), ("IDSAT_N", 620.0, 15.0), ("IDSAT_P", -280.0, 8.0),
    ("IOFF_N", 1.2, 0.1), ("IOFF_P", 1.1, 0.1), ("RSH_POLY", 7.5, 0.2), ("RSH_NW", 950.0, 25.0),
    ("RSH_PW", 1100.0, 30.0), ("CONT_N", 12.0, 0.6), ("CONT_P", 14.0, 0.7), ("VIA1", 2.1, 0.1),
    ("VIA2", 2.3, 0.1), ("BV_GATE", 7.8, 0.2), ("CAP_MIM", 2.05, 0.03), ("LEAK_N", 0.0, 0.8),
    ("TOX_N", 2.6, 0.04), ("TOX_P", 2.7, 0.04), ("GM_N", 410.0, 12.0), ("RING_OSC", 1.75, 0.05),
]
BOGUS = [101010, 1.0e7, -101010, -1.0e7, 5000000, 5000500, -1.0e6, 1.0e6]


def sql_array(values) -> str:
    return "array(" + ", ".join(repr(v) for v in values) + ")"


names = sql_array([p[0] for p in PARAMS])
means = sql_array([float(p[1]) for p in PARAMS])
sds = sql_array([float(p[2]) for p in PARAMS])
P = len(PARAMS)

# Shared expressions: lot / wafer ids, experiment, split, tool.
LOT_ID = "concat('L', lpad(cast(lot AS string), 4, '0'))"
WAFER_ID = "lpad(cast(wafer + 1 AS string), 2, '0')"
EXPERIMENT = "concat('EXP-0', cast(floor(lot / 10) + 1 AS string))"
SPLIT = "CASE WHEN wafer % 2 = 1 THEN 'experiment' ELSE 'baseline' END"
TOOL = "concat('TST', cast((lot * 7 + wafer) % 6 AS string))"

# COMMAND ----------

# wafer_splits: one row per lot x wafer
splits = (
    dg.DataGenerator(spark, name="wafer_splits", rows=N_LOTS * WAFERS, partitions=4)  # noqa: F821
    .withColumn("lot", "int", expr=f"floor(id / {WAFERS})")
    .withColumn("wafer", "int", expr=f"id % {WAFERS}")
    .build()
    .select(
        F.expr(EXPERIMENT).alias("experiment_id"),
        F.expr(LOT_ID).alias("lot_id"),
        F.expr(WAFER_ID).alias("wafer_id"),
        F.expr(SPLIT).alias("split"),
        F.expr(
            "CASE floor(lot / 10) WHEN 1 THEN 'New implant recipe' WHEN 3 THEN 'Anneal +5 C' "
            "ELSE 'Tool qualification' END"
        ).alias("description"),
    )
)
splits.write.mode("overwrite").saveAsTable(f"{target}.wafer_splits")

# COMMAND ----------

# param_measurements: one row per lot x wafer x site x parameter
rows = N_LOTS * WAFERS * SITES * P
base = (
    dg.DataGenerator(spark, name="param_measurements", rows=rows, partitions=32)  # noqa: F821
    .withColumn("p", "int", expr=f"id % {P}")
    .withColumn("site", "int", expr=f"floor(id / {P}) % {SITES}")
    .withColumn("wafer", "int", expr=f"floor(id / {P * SITES}) % {WAFERS}")
    .withColumn("lot", "int", expr=f"floor(id / {P * SITES * WAFERS})")
    .withColumn("z", "double", expr="randn()")
    .withColumn("u", "double", expr="rand()")
    .withColumn("u2", "double", expr="rand()")
    .build()
)
measurements = (
    base.withColumn("test_txt", F.expr(f"element_at({names}, p + 1)"))
    .withColumn("mean", F.expr(f"element_at({means}, p + 1)"))
    .withColumn("sd", F.expr(f"element_at({sds}, p + 1)"))
    .withColumn("experiment_id", F.expr(EXPERIMENT))
    .withColumn("split", F.expr(SPLIT))
    .withColumn("tool_id", F.expr(TOOL))
    .withColumn(
        "value",
        F.expr("CASE WHEN test_txt = 'LEAK_N' THEN exp(mean + sd * z) ELSE mean + sd * z END"),
    )
    # Story: real shift in EXP-02 for VTN and IDSAT_N
    .withColumn(
        "value",
        F.expr(
            "value + CASE WHEN experiment_id = 'EXP-02' AND split = 'experiment' "
            "AND test_txt IN ('VTN', 'IDSAT_N') THEN 1.0 * sd ELSE 0 END"
        ),
    )
    # Story: tool TST3 makes RSH_POLY outliers in the experiment split
    .withColumn(
        "value",
        F.expr(
            "value + CASE WHEN test_txt = 'RSH_POLY' AND split = 'experiment' "
            "AND tool_id = 'TST3' AND u < 0.15 THEN 8 * sd ELSE 0 END"
        ),
    )
    # Story: bogus values the pipeline removes
    .withColumn(
        "result_dbl",
        F.expr(f"CASE WHEN u2 < 0.005 THEN element_at({sql_array(BOGUS)}, "
               f"cast(floor(u * {len(BOGUS)}) AS int) + 1) ELSE value END"),
    )
    .select(
        F.expr(LOT_ID).alias("lot_id"),
        F.expr(WAFER_ID).alias("wafer_id"),
        F.expr("site % 10 * 2 + 3").alias("die_x"),
        F.expr("floor(site / 10) * 2 + 3").alias("die_y"),
        "test_txt",
        "result_dbl",
        F.expr("timestamp'2026-09-01' + make_interval(0, 0, 0, lot, wafer, 0, 0)").alias("test_ts"),
        "tool_id",
    )
)
measurements.write.mode("overwrite").saveAsTable(f"{target}.param_measurements")

# COMMAND ----------

# die_results: one row per die on a circular wafer
center = (GRID - 1) / 2
dies = (
    dg.DataGenerator(spark, name="die_results", rows=N_LOTS * WAFERS * GRID * GRID, partitions=16)  # noqa: F821
    .withColumn("d", "int", expr=f"id % {GRID * GRID}")
    .withColumn("wafer", "int", expr=f"floor(id / {GRID * GRID}) % {WAFERS}")
    .withColumn("lot", "int", expr=f"floor(id / {GRID * GRID * WAFERS})")
    .withColumn("u", "double", expr="rand()")
    .withColumn("u2", "double", expr="rand()")
    .build()
    .withColumn("die_x", F.expr(f"d % {GRID}"))
    .withColumn("die_y", F.expr(f"floor(d / {GRID})"))
    .withColumn("r", F.expr(f"sqrt(pow(die_x - {center}, 2) + pow(die_y - {center}, 2))"))
    .where(F.col("r") <= center)
    .withColumn("product", F.expr("element_at(array('MCU-A12', 'MCU-B07', 'RF-C33', 'PMIC-D21'), lot % 4 + 1)"))
    .withColumn("fab", F.expr("element_at(array('FAB1', 'FAB2', 'FAB3'), lot % 3 + 1)"))
    # Story: RF-C33 has an edge-die failure ring
    .withColumn(
        "fail_p",
        F.expr(f"CASE WHEN product = 'RF-C33' AND r > {center - 1.5} THEN 0.45 ELSE 0.06 END"),
    )
    .withColumn("passed", F.expr("u >= fail_p"))
    # Story: bin 4 dominates failures in FAB2
    .withColumn(
        "hard_bin",
        F.expr(
            "CASE WHEN passed THEN 1 WHEN fab = 'FAB2' AND u2 < 0.5 THEN 4 "
            "ELSE 2 + cast(floor(u2 * 8) AS int) END"
        ),
    )
    .select(
        "product",
        "fab",
        F.expr(LOT_ID).alias("lot_id"),
        F.expr(WAFER_ID).alias("wafer_id"),
        "die_x",
        "die_y",
        F.expr("timestamp'2026-09-01' + make_interval(0, 0, 0, lot, wafer, 0, 0)").alias("test_ts"),
        F.expr(TOOL).alias("tool_id"),
        "hard_bin",
        "passed",
    )
)
dies.write.mode("overwrite").saveAsTable(f"{target}.die_results")

# COMMAND ----------

# Quick check: row counts, and the EXP-02 shift is visible.
for t in ("wafer_splits", "param_measurements", "die_results"):
    print(t, spark.table(f"{target}.{t}").count())  # noqa: F821
display(  # noqa: F821
    spark.sql(f"""
        SELECT s.split, m.test_txt, round(avg(m.result_dbl), 4) AS mean
        FROM {target}.param_measurements m
        JOIN {target}.wafer_splits s USING (lot_id, wafer_id)
        WHERE s.experiment_id = 'EXP-02' AND m.test_txt IN ('VTN', 'IDSAT_N')
          AND abs(m.result_dbl) < 1e5
        GROUP BY ALL ORDER BY 2, 1
    """)  # noqa: F821
)
