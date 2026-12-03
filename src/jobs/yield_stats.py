"""Lakeflow Job task: run the split analysis for one experiment and append the results to Delta.

stats.run_split_analysis is the exact function the Day 1 app called. Only where it runs changed.
"""

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

# The bundle syncs src/ as-is: put the app's modules (stats, settings, data) on the path.
HERE = Path(__file__).resolve().parent if "__file__" in globals() else Path(sys.argv[0]).parent
sys.path.insert(0, str(HERE.parent / "yield_app"))

import data  # noqa: E402  -- data.table() only; the job reads through spark
import stats  # noqa: E402
from settings import load_settings  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--experiment-id", required=True)
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--run-label", default="manual")
    p.add_argument("--run-id", default="local")
    return p.parse_args(argv)


def add_run_columns(
    frame: pd.DataFrame, args: argparse.Namespace, computed_at: datetime
) -> pd.DataFrame:
    return frame.assign(
        experiment_id=args.experiment_id,
        run_id=str(args.run_id),
        run_label=args.run_label,
        computed_at=computed_at,
    )


def main(argv: list[str] | None = None) -> None:
    from pyspark.sql import SparkSession

    args = parse_args(argv)
    settings_dict = load_settings(env={"YIELD_CATALOG": args.catalog, "YIELD_SCHEMA": args.schema})
    spark = SparkSession.builder.getOrCreate()
    m, s = (
        data.table(settings_dict, "param_measurements"),
        data.table(settings_dict, "wafer_splits"),
    )
    measurements = spark.sql(
        f"SELECT m.test_txt, s.split, m.result_dbl, m.tool_id FROM {m} m "
        f"JOIN {s} s ON m.lot_id = s.lot_id AND m.wafer_id = s.wafer_id "
        f"WHERE s.experiment_id = :exp",
        args={"exp": args.experiment_id},
    ).toPandas()

    summary, details = stats.run_split_analysis(measurements, settings_dict)
    computed_at = datetime.now(UTC)
    for frame, key in ((summary, "split_results"), (details, "split_results_details")):
        (
            spark.createDataFrame(add_run_columns(frame, args, computed_at))
            .write.mode("append")
            .option("mergeSchema", "true")
            .saveAsTable(data.table(settings_dict, key))
        )
    print(
        json.dumps(
            {
                "event": "yield_stats_done",
                "experiment_id": args.experiment_id,
                "run_id": str(args.run_id),
                "parameters": len(summary),
            }
        )
    )


if __name__ == "__main__":
    main()
