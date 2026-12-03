"""Split analysis: a scaled-down run_cab_analysis() (12 R steps -> 8 Python steps).

cp-0 stub. Demo 4 writes remove_bogus and get_counts live, then pulls the rest from cp-2:
    git checkout cp-2 -- src/yield_app/stats.py
"""

import pandas as pd

KEYS = ["test_txt", "split"]


def remove_bogus(df: pd.DataFrame, settings_dict: dict) -> pd.DataFrame:
    """Step 0 (R: rmv_bogus): drop rows whose result_dbl is in statistical_analysis.bogus_values."""
    raise NotImplementedError


def get_counts(df: pd.DataFrame) -> pd.DataFrame:
    """Step 1 (R: get_counts): observations_count and observations_no_na_count per KEYS."""
    raise NotImplementedError


def run_split_analysis(df: pd.DataFrame, settings_dict: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Chain the 8 steps. Returns (summary_df, details_df)."""
    raise NotImplementedError
