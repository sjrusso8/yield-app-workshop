import copy
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

CONFIG = Path(__file__).parents[1] / "src" / "yield_app" / "config.yaml"


@pytest.fixture
def settings_dict() -> dict:
    s = yaml.safe_load(CONFIG.read_text())
    s["statistical_analysis"]["bootstrap"]["n_boot"] = 50  # keep unit tests fast
    s["env_name"], s["env"] = "local", s["environments"]["local"]
    s["data"]["schema"] = "tester"
    return copy.deepcopy(s)


@pytest.fixture
def measurements() -> pd.DataFrame:
    """Small split data: a real shift (VTN), a lognormal (LEAK), an outlier cluster (RSH)."""
    rng = np.random.default_rng(0)
    n = 400
    frames = []
    for split in ("baseline", "experiment"):
        shift = 2.0 if split == "experiment" else 0.0
        vtn = rng.normal(10 + shift, 1, n)
        leak = rng.lognormal(0, 0.8, n)
        rsh = rng.normal(50, 2, n)
        tools = np.where(np.arange(n) < 40, "TST3", "TST1")
        if split == "experiment":
            rsh[:40] += 30  # the outlier cluster, all from one tool
        for name, values in (("VTN", vtn), ("LEAK", leak), ("RSH", rsh)):
            frames.append(
                pd.DataFrame(
                    {"test_txt": name, "split": split, "result_dbl": values, "tool_id": tools}
                )
            )
    df = pd.concat(frames, ignore_index=True)
    df.loc[[0, 1, 2], "result_dbl"] = [101010, 1.0e7, -101010]  # bogus values
    return df
