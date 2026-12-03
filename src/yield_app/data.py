"""All warehouse reads. The only module that knows which identity queries run as.

Locally: your Databricks CLI profile. In the app: a token for the NXP service principal, from a
workspace secret scope (option A) or a Unity Catalog secret (option B). In the workshop, your own
personal access token stands in for it.
"""

import os

import pandas as pd
from databricks import sql
from databricks.sdk.core import Config


def table(settings_dict: dict, key: str) -> str:
    """Fully qualified, backtick-quoted name. `1dp_mfg_sbx` starts with a digit, so always quote."""
    d = settings_dict["data"]
    return ".".join(f"`{part}`" for part in (d["catalog"], d["schema"], d["tables"][key]))


def _nxp_sp_secret() -> str:
    if "NXP_SP_TOKEN" in os.environ:  # option A: injected from the app's secret resource
        return os.environ["NXP_SP_TOKEN"]
    # Option B: read a Unity Catalog secret as the app's own service principal.
    # shortcut: SDK method taken from the docs, not yet run in the Apps runtime;
    # verify it before Day 1.
    from databricks.sdk import WorkspaceClient

    secret = WorkspaceClient().secrets_uc.get_secret(
        os.environ["NXP_SP_SECRET_NAME"], include_value=True
    )
    return secret.effective_value


def config(settings_dict: dict) -> Config:
    if settings_dict["env_name"] == "app":
        return Config(
            host=os.environ["DATABRICKS_HOST"],
            token=_nxp_sp_secret(),
            auth_type="pat",  # the runtime also sets the app SP's OAuth env vars; use the token
        )
    return Config(profile=settings_dict["env"]["profile"])


def _http_path(settings_dict: dict) -> str:
    warehouse_id = os.environ.get("DATABRICKS_WAREHOUSE_ID")  # set in the app by app.yaml
    if warehouse_id:
        return f"/sql/1.0/warehouses/{warehouse_id}"
    return settings_dict["sql_warehouse"]["http_path"]


def query(settings_dict: dict, statement: str, params: dict | None = None) -> pd.DataFrame:
    cfg = config(settings_dict)
    with (
        sql.connect(
            server_hostname=cfg.host,
            http_path=_http_path(settings_dict),
            credentials_provider=lambda: cfg.authenticate,
        ) as conn,
        conn.cursor() as cur,
    ):
        cur.execute(statement, params or {})
        return cur.fetchall_arrow().to_pandas()


def load_experiments(settings_dict: dict) -> pd.DataFrame:
    return query(
        settings_dict,
        f"SELECT experiment_id, first(description) AS description "
        f"FROM {table(settings_dict, 'wafer_splits')} "
        f"GROUP BY experiment_id ORDER BY experiment_id",
    )


def load_parameters(settings_dict: dict) -> list[str]:
    df = query(
        settings_dict,
        f"SELECT DISTINCT test_txt FROM {table(settings_dict, 'param_measurements')} ORDER BY 1",
    )
    return df["test_txt"].tolist()


def load_yield_context(settings_dict: dict, experiment_id: str) -> dict[str, pd.DataFrame]:
    """The fast path: per-split yield, fail-bin Pareto, and the worst wafer's map."""
    dies, splits = table(settings_dict, "die_results"), table(settings_dict, "wafer_splits")
    joined = (
        f"FROM {dies} d JOIN {splits} s ON d.lot_id = s.lot_id AND d.wafer_id = s.wafer_id "
        f"WHERE s.experiment_id = :exp"
    )
    p = {"exp": experiment_id}
    summary = query(
        settings_dict,
        f"SELECT s.split, count(DISTINCT d.lot_id) AS lots, "
        f"count(DISTINCT d.lot_id || '/' || d.wafer_id) AS wafers, "
        f"avg(CAST(d.passed AS INT)) AS yield "
        f"{joined} GROUP BY s.split",
        p,
    )
    pareto = query(
        settings_dict,
        f"SELECT d.hard_bin, count(*) AS n {joined} AND NOT d.passed "
        f"GROUP BY d.hard_bin ORDER BY n DESC",
        p,
    )
    wafer_map = query(
        settings_dict,
        f"WITH w AS (SELECT d.lot_id, d.wafer_id, avg(CAST(d.passed AS INT)) AS y {joined} "
        f"GROUP BY d.lot_id, d.wafer_id ORDER BY y LIMIT 1) "
        f"SELECT d.lot_id, d.wafer_id, d.die_x, d.die_y, d.passed, d.hard_bin "
        f"FROM {dies} d JOIN w ON d.lot_id = w.lot_id AND d.wafer_id = w.wafer_id",
        p,
    )
    return {"summary": summary, "pareto": pareto, "wafer_map": wafer_map}


def load_results(
    settings_dict: dict, experiment_id: str, run_id: str | None = None
) -> pd.DataFrame:
    """The yield_stats job's summary for one experiment: a given run, or the latest one."""
    results = table(settings_dict, "split_results")
    params = {"exp": experiment_id}
    if run_id is None:
        latest = f"SELECT max_by(run_id, computed_at) FROM {results} WHERE experiment_id = :exp"
        run_filter = f"run_id = ({latest})"
    else:
        run_filter, params["run"] = "run_id = :run", str(run_id)
    sql = f"SELECT * FROM {results} WHERE experiment_id = :exp AND {run_filter} ORDER BY test_txt"
    return query(settings_dict, sql, params)


def load_measurements(settings_dict: dict, experiment_id: str, params: list[str]) -> pd.DataFrame:
    """The input to stats.run_split_analysis: test_txt, split, result_dbl, tool_id."""
    names = {f"p{i}": v for i, v in enumerate(params)}
    in_list = ", ".join(f":{k}" for k in names)
    return query(
        settings_dict,
        f"SELECT m.test_txt, s.split, m.result_dbl, m.tool_id "
        f"FROM {table(settings_dict, 'param_measurements')} m "
        f"JOIN {table(settings_dict, 'wafer_splits')} s "
        f"ON m.lot_id = s.lot_id AND m.wafer_id = s.wafer_id "
        f"WHERE s.experiment_id = :exp AND m.test_txt IN ({in_list})",
        {"exp": experiment_id, **names},
    )
