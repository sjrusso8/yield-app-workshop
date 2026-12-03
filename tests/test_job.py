from datetime import UTC, datetime

import pandas as pd

import data
import yield_stats


def test_parse_args_and_run_columns():
    args = yield_stats.parse_args(
        ["--experiment-id", "EXP-02", "--catalog", "c", "--schema", "s", "--run-id", "42"]
    )
    out = yield_stats.add_run_columns(
        pd.DataFrame({"x": [1, 2]}), args, datetime(2026, 12, 1, tzinfo=UTC)
    )
    assert out[["experiment_id", "run_id", "run_label"]].iloc[0].tolist() == [
        "EXP-02",
        "42",
        "manual",
    ]


def test_load_results_latest_vs_given_run(monkeypatch, settings_dict):
    seen = []
    monkeypatch.setattr(data, "query", lambda sd, sql, params=None: seen.append((sql, params)))
    data.load_results(settings_dict, "EXP-02")
    data.load_results(settings_dict, "EXP-02", run_id=7)
    (latest_sql, latest_params), (run_sql, run_params) = seen
    assert "max_by(run_id, computed_at)" in latest_sql and latest_params == {"exp": "EXP-02"}
    assert run_params == {"exp": "EXP-02", "run": "7"}
    assert "`1dp_mfg_sbx`.`tester`.`split_results`" in run_sql
