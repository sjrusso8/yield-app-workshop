"""Split analysis: a scaled-down run_cab_analysis() (12 R steps -> 8 Python steps).

Every function is pure: pandas in, pandas out, no Shiny and no I/O. Input rows have the columns
test_txt, split ("baseline" / "experiment"), result_dbl and tool_id.
Day 2 moves run_split_analysis() into a Lakeflow Job unchanged.
"""

import logging
import math
import time

import numpy as np
import pandas as pd
from scipy import stats as st

log = logging.getLogger(__name__)
KEYS = ["test_txt", "split"]


# Step 0 -- R: rmv_bogus
def remove_bogus(df: pd.DataFrame, settings_dict: dict) -> pd.DataFrame:
    bogus = settings_dict["statistical_analysis"]["bogus_values"]
    mask = df["result_dbl"].isin(bogus)
    log.info("remove_bogus: dropped %d of %d rows", int(mask.sum()), len(df))
    return df[~mask]


# Step 1 -- R: get_counts
def get_counts(df: pd.DataFrame) -> pd.DataFrame:
    g = df.groupby(KEYS)["result_dbl"]
    return pd.DataFrame(
        {
            "observations_count": g.size(),
            "observations_no_na_count": g.apply(lambda s: int(np.isfinite(s).sum())),
        }
    ).reset_index()


# Step 2 -- R: get_valid_data
def get_valid_data(df: pd.DataFrame, counts: pd.DataFrame, settings_dict: dict) -> pd.DataFrame:
    cfg = settings_dict["statistical_analysis"]["valid_data"]
    if cfg["remove_na"]:
        df = df[np.isfinite(df["result_dbl"])]
    ok = counts[counts["observations_no_na_count"] >= cfg["min_obs"]]
    # Keep only parameters that still have both splits to compare.
    both = ok.groupby("test_txt")["split"].nunique().loc[lambda s: s == 2].index
    ok = ok[ok["test_txt"].isin(both)]
    return df.merge(ok[KEYS], on=KEYS)


# Step 3 -- R: get_winsorized_mean
def get_winsorized_mean(df: pd.DataFrame, settings_dict: dict) -> pd.DataFrame:
    lo, hi = settings_dict["statistical_analysis"]["mean"]["probs"]

    def wmean(s: pd.Series) -> float:
        return float(s.clip(s.quantile(lo), s.quantile(hi)).mean())

    return df.groupby(KEYS)["result_dbl"].apply(wmean).rename("mean").reset_index()


def _huber_beta(k: float) -> float:
    """E[psi(Z)^2] for Z ~ N(0, 1): makes the scale estimate consistent at the normal."""
    return (2 * st.norm.cdf(k) - 1) - 2 * k * st.norm.pdf(k) + 2 * k * k * (1 - st.norm.cdf(k))


def huber_location_scale(
    x: list[float], k: float, tol: float, max_iter: int
) -> tuple[float, float]:
    """Huber's proposal 2 (as in MASS::hubers): joint robust location and scale.

    A plain Python loop on purpose: it mirrors the R iterative version, and it's the slow part
    that Day 2 moves into a job.
    """
    n = len(x)
    xs = sorted(x)
    mu = xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2
    dev = sorted(abs(v - mu) for v in x)
    s = 1.4826 * (dev[n // 2] if n % 2 else (dev[n // 2 - 1] + dev[n // 2]) / 2)
    if s == 0:
        return mu, 0.0
    beta = _huber_beta(k)
    for iteration in range(max_iter):  # noqa: B007 -- named for the debugger demo
        psi_sum = 0.0
        psi_sq = 0.0
        for v in x:
            r = (v - mu) / s
            p = k if r > k else (-k if r < -k else r)
            psi_sum += p
            psi_sq += p * p
        mu_new = mu + s * psi_sum / n
        s_new = s * math.sqrt(psi_sq / (n * beta))
        done = abs(mu_new - mu) < tol * s and abs(s_new / s - 1) < tol
        mu, s = mu_new, s_new
        if done:
            break
    return mu, s


# Step 4 -- R: get_hubers_stddev
def get_hubers_stddev(df: pd.DataFrame, settings_dict: dict) -> pd.DataFrame:
    cfg = settings_dict["statistical_analysis"]["stddev"]
    rows = []
    for (test_txt, split), s in df.groupby(KEYS)["result_dbl"]:
        _, s0 = huber_location_scale(s.tolist(), cfg["k"], cfg["tol"], cfg["max_iter"])
        rows.append({"test_txt": test_txt, "split": split, "s0": s0})
    return pd.DataFrame(rows)


# Step 5 -- equivalence test (TOST) + bootstrap CI on the mean difference
def equivalence_test(
    df: pd.DataFrame, means: pd.DataFrame, stddevs: pd.DataFrame, settings_dict: dict
) -> pd.DataFrame:
    cfg = settings_dict["statistical_analysis"]
    eq, boot = cfg["equivalence"], cfg["bootstrap"]
    rng = np.random.default_rng(boot["seed"])
    stats_ = means.merge(stddevs, on=KEYS).set_index(KEYS)
    rows = []
    for test_txt, g in df.groupby("test_txt"):
        base = g.loc[g["split"] == "baseline", "result_dbl"].to_numpy()
        exp = g.loc[g["split"] == "experiment", "result_dbl"].to_numpy()
        mb, sb = stats_.loc[(test_txt, "baseline"), ["mean", "s0"]]
        me, se_ = stats_.loc[(test_txt, "experiment"), ["mean", "s0"]]
        diff = me - mb
        vb, ve = sb**2 / len(base), se_**2 / len(exp)
        se = math.sqrt(vb + ve) or float("nan")
        dof = (vb + ve) ** 2 / (vb**2 / (len(base) - 1) + ve**2 / (len(exp) - 1)) if se else 1.0
        epsilon = eq["epsilon_factor"] * sb
        p_lower = 1 - st.t.cdf((diff + epsilon) / se, dof)
        p_upper = st.t.cdf((diff - epsilon) / se, dof)
        eq_pval = float(max(p_lower, p_upper))
        boot_diffs = [
            rng.choice(exp, len(exp)).mean() - rng.choice(base, len(base)).mean()
            for _ in range(boot["n_boot"])
        ]
        ci_low, ci_high = np.percentile(boot_diffs, [2.5, 97.5])
        rows.append(
            {
                "test_txt": test_txt,
                "mean_diff": diff,
                "ci_low": ci_low,
                "ci_high": ci_high,
                "epsilon": epsilon,
                "eq_pval": eq_pval,
                "eq_fail": eq_pval > eq["alpha"],
            }
        )
    return pd.DataFrame(rows)


# Step 6 -- R: fit_distribution UDF (normal vs lognormal by log-likelihood)
def fit_distribution(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (test_txt, split), s in df.groupby(KEYS)["result_dbl"]:
        x = s.to_numpy()
        ll_norm = float(st.norm.logpdf(x, x.mean(), x.std() or 1e-12).sum())
        ll_lognorm = -np.inf
        if (x > 0).all():
            lx = np.log(x)
            ll_lognorm = float((st.norm.logpdf(lx, lx.mean(), lx.std() or 1e-12) - lx).sum())
        best = "lognormal" if ll_lognorm > ll_norm else "normal"
        rows.append(
            {
                "test_txt": test_txt,
                "split": split,
                "distribution": best,
                "log_likelihood": max(ll_norm, ll_lognorm),
            }
        )
    return pd.DataFrame(rows)


# Step 7 -- outliers + Fisher exact test (R: phyper)
def outlier_test(df: pd.DataFrame, settings_dict: dict) -> pd.DataFrame:
    cfg = settings_dict["statistical_analysis"]["outliers"]
    rows = []
    for test_txt, g in df.groupby("test_txt"):
        base = g.loc[g["split"] == "baseline", "result_dbl"]
        q1, q3 = base.quantile([0.25, 0.75])
        lb, ub = q1 - cfg["iqr_multiplier"] * (q3 - q1), q3 + cfg["iqr_multiplier"] * (q3 - q1)
        out = (g["result_dbl"] < lb) | (g["result_dbl"] > ub)
        n_out = out.groupby(g["split"]).sum()
        n = g.groupby("split").size()
        table = [
            [int(n_out.get("experiment", 0)), int(n["experiment"] - n_out.get("experiment", 0))],
            [int(n_out.get("baseline", 0)), int(n["baseline"] - n_out.get("baseline", 0))],
        ]
        pval = float(st.fisher_exact(table, alternative="greater").pvalue)
        rows.append(
            {
                "test_txt": test_txt,
                "lower_boundary": lb,
                "upper_boundary": ub,
                "n_outlier_baseline": table[1][0],
                "n_outlier_experiment": table[0][0],
                "outlier_pval": pval,
                "outlier_flag": pval < cfg["alpha"],
            }
        )
    return pd.DataFrame(rows)


def run_split_analysis(df: pd.DataFrame, settings_dict: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Chain the 8 steps. Returns (summary_df: one row per test_txt, details_df: long key/value)."""
    t0 = time.perf_counter()
    df = remove_bogus(df, settings_dict)
    counts = get_counts(df)
    valid = get_valid_data(df, counts, settings_dict)
    means = get_winsorized_mean(valid, settings_dict)
    stddevs = get_hubers_stddev(valid, settings_dict)
    eq = equivalence_test(valid, means, stddevs, settings_dict)
    dist = fit_distribution(valid)
    outliers = outlier_test(valid, settings_dict)

    def wide(frame: pd.DataFrame, col: str) -> pd.DataFrame:
        w = frame.pivot(index="test_txt", columns="split", values=col)
        return w.rename(columns=lambda c: f"{col}_{c}")

    ratio = settings_dict["statistical_analysis"]["stddev"]["ratio_limit"]
    summary = (
        wide(counts, "observations_no_na_count")
        .join(wide(means, "mean"))
        .join(wide(stddevs, "s0"))
        .join(wide(dist, "distribution"))
        .reset_index()
        .merge(eq, on="test_txt")
        .merge(outliers, on="test_txt")
    )
    s0_ratio = summary["s0_experiment"] / summary["s0_baseline"]
    summary["stddev_flag"] = (s0_ratio > ratio) | (s0_ratio < 1 / ratio)
    details = summary.melt(id_vars="test_txt", var_name="key", value_name="value")
    details["value"] = details["value"].astype(str)
    log.info("run_split_analysis: %d parameters in %.1f s", len(summary), time.perf_counter() - t0)
    return summary, details
