"""Start the yield_stats job and wait for it, as the app's own service principal.

The only module that triggers jobs. UC reads still go through data.py as the NXP service principal.
"""

import asyncio
import os
import time

from databricks.sdk import WorkspaceClient

TERMINAL = {"TERMINATED", "SKIPPED", "INTERNAL_ERROR"}


def client(settings_dict: dict) -> WorkspaceClient:
    # In the app, WorkspaceClient() uses the app SP that the runtime injects as env vars.
    if settings_dict["env_name"] == "app":
        return WorkspaceClient()
    return WorkspaceClient(profile=settings_dict["env"]["profile"])


def job_id(settings_dict: dict, env=None) -> int:
    env = os.environ if env is None else env
    value = env.get("YIELD_STATS_JOB_ID") or settings_dict["jobs"]["yield_stats_id"]
    if not value:
        raise RuntimeError(
            "No yield_stats job id: the app gets YIELD_STATS_JOB_ID from its job resource; "
            "locally, set jobs.yield_stats_id in config.yaml (databricks bundle summary shows it)."
        )
    return int(value)


def start_run(w, settings_dict: dict, experiment_id: str) -> int:
    d = settings_dict["data"]
    params = {"experiment_id": experiment_id, "catalog": d["catalog"], "schema": d["schema"]}
    return w.jobs.run_now(
        job_id=job_id(settings_dict), job_parameters={**params, "run_label": "app"}
    ).run_id


def run_state(run) -> dict:
    """Plain strings from a jobs Run: life cycle, result, and whether it's finished."""
    s = run.state
    life = getattr(s.life_cycle_state, "value", s.life_cycle_state)
    result = getattr(s.result_state, "value", s.result_state) if s.result_state else None
    return {
        "life_cycle": life,
        "result": result,
        "done": life in TERMINAL,
        "ok": result == "SUCCESS",
    }


async def wait_for_run(
    get_run,
    run_id: int,
    *,
    interval: float = 5.0,
    timeout: float = 1800.0,
    progress: dict | None = None,
    sleep=asyncio.sleep,
    clock=time.monotonic,
) -> dict:
    """Poll get_run (blocking, so it runs in a thread) until the run finishes, without blocking."""
    loop = asyncio.get_running_loop()
    start = clock()
    while True:
        state = run_state(await loop.run_in_executor(None, get_run, run_id))
        if progress is not None:
            progress.update(state)
        if state["done"]:
            return {"run_id": run_id, **state}
        if clock() - start > timeout:
            raise TimeoutError(f"run {run_id} still {state['life_cycle']} after {timeout:.0f} s")
        await sleep(interval)
