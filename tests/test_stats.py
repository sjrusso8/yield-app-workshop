import numpy as np
import pandas as pd
import pytest

import stats


def test_remove_bogus(measurements, settings_dict):
    out = stats.remove_bogus(measurements, settings_dict)
    assert len(out) == len(measurements) - 3


def test_counts_and_valid_data(measurements, settings_dict):
    counts = stats.get_counts(measurements)
    assert set(counts.columns) >= {"observations_count", "observations_no_na_count"}
    settings_dict["statistical_analysis"]["valid_data"]["min_obs"] = 10_000
    assert stats.get_valid_data(measurements, counts, settings_dict).empty


def test_winsorized_mean_resists_bogus(measurements, settings_dict):
    means = stats.get_winsorized_mean(measurements, settings_dict).set_index(["test_txt", "split"])
    assert means.loc[("VTN", "baseline"), "mean"] == pytest.approx(10, abs=0.3)


def test_huber_on_known_sample():
    # Used by the demo/failing-test branch: the instructor breaks the expected value below.
    x = [1.0, 2.0, 3.0, 4.0, 5.0, 100.0]
    mu, s = stats.huber_location_scale(x, k=1.5, tol=1e-6, max_iter=50)
    assert mu == pytest.approx(3.0, abs=0.2)  # demo-failing-test
    assert 1.0 < s < 4.0  # robust: far below the plain std (~39)


def test_huber_matches_std_on_normal_data():
    x = np.random.default_rng(1).normal(0, 2, 2000).tolist()
    _, s = stats.huber_location_scale(x, k=1.5, tol=1e-6, max_iter=50)
    assert s == pytest.approx(2, rel=0.05)


def test_run_split_analysis_finds_the_stories(measurements, settings_dict):
    summary, details = stats.run_split_analysis(measurements, settings_dict)
    s = summary.set_index("test_txt")
    assert bool(s.loc["VTN", "eq_fail"]) is True  # real shift
    assert bool(s.loc["LEAK", "eq_fail"]) is False
    assert s.loc["LEAK", "distribution_baseline"] == "lognormal"  # heavy tail
    assert s.loc["VTN", "distribution_baseline"] == "normal"
    assert bool(s.loc["RSH", "outlier_flag"]) is True  # outlier cluster
    assert bool(s.loc["VTN", "outlier_flag"]) is False
    assert s.loc["VTN", "ci_low"] < s.loc["VTN", "mean_diff"] < s.loc["VTN", "ci_high"]
    assert set(details.columns) == {"test_txt", "key", "value"}


def test_parameter_with_one_split_is_dropped(measurements, settings_dict):
    df = pd.concat(
        [
            measurements,
            pd.DataFrame(
                {
                    "test_txt": "ONLY_BASE",
                    "split": "baseline",
                    "result_dbl": np.arange(200.0),
                    "tool_id": "T",
                }
            ),
        ]
    )
    summary, _ = stats.run_split_analysis(df, settings_dict)
    assert "ONLY_BASE" not in set(summary["test_txt"])
