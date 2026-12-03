"""Integration test: reads your generated table on serverless through Databricks Connect."""

import configparser
from pathlib import Path

import pytest

from settings import load_settings

PROFILE = "mfg-sbx"


def _has_profile() -> bool:
    cfg = configparser.ConfigParser()
    cfg.read(Path.home() / ".databrickscfg")
    return cfg.has_section(PROFILE)


@pytest.mark.connect
@pytest.mark.skipif(not _has_profile(), reason=f"no [{PROFILE}] profile in ~/.databrickscfg")
def test_read_param_measurements():
    from databricks.connect import DatabricksSession

    import data

    settings_dict = load_settings()
    spark = DatabricksSession.builder.serverless().profile(PROFILE).getOrCreate()
    df = spark.table(data.table(settings_dict, "param_measurements"))  # backtick-quoted on purpose
    assert df.limit(10).count() == 10
