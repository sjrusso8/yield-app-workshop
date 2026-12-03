import asyncio
from types import SimpleNamespace

import pytest

import runner


def run(life, result=None):
    return SimpleNamespace(state=SimpleNamespace(life_cycle_state=life, result_state=result))


def test_job_id_from_env_then_config(settings_dict):
    assert runner.job_id(settings_dict, env={"YIELD_STATS_JOB_ID": "123"}) == 123
    settings_dict["jobs"]["yield_stats_id"] = 7
    assert runner.job_id(settings_dict, env={}) == 7
    settings_dict["jobs"]["yield_stats_id"] = None
    with pytest.raises(RuntimeError, match="YIELD_STATS_JOB_ID"):
        runner.job_id(settings_dict, env={})


def test_start_run_passes_settings(settings_dict, monkeypatch):
    monkeypatch.setenv("YIELD_STATS_JOB_ID", "99")
    calls = []

    def run_now(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(run_id=5)

    w = SimpleNamespace(jobs=SimpleNamespace(run_now=run_now))
    assert runner.start_run(w, settings_dict, "EXP-02") == 5
    assert calls[0]["job_id"] == 99
    assert calls[0]["job_parameters"] == {
        "experiment_id": "EXP-02",
        "catalog": "1dp_mfg_sbx",
        "schema": "tester",
        "run_label": "app",
    }


def test_wait_for_run_polls_until_terminated():
    states = iter([run("PENDING"), run("RUNNING"), run("TERMINATED", "SUCCESS")])
    sleeps, progress = [], {}

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    final = asyncio.run(
        runner.wait_for_run(
            lambda rid: next(states), 5, interval=2, sleep=fake_sleep, progress=progress
        )
    )
    assert final == {
        "run_id": 5,
        "life_cycle": "TERMINATED",
        "result": "SUCCESS",
        "done": True,
        "ok": True,
    }
    assert sleeps == [2, 2] and progress["life_cycle"] == "TERMINATED"


def test_wait_for_run_times_out():
    clock = iter([0, 10, 20, 9999])

    async def no_sleep(seconds):
        pass

    with pytest.raises(TimeoutError, match="RUNNING"):
        asyncio.run(
            runner.wait_for_run(
                lambda rid: run("RUNNING"), 1, timeout=60, sleep=no_sleep, clock=lambda: next(clock)
            )
        )


def test_failed_run_is_done_but_not_ok():
    assert runner.run_state(run("TERMINATED", "FAILED")) == {
        "life_cycle": "TERMINATED",
        "result": "FAILED",
        "done": True,
        "ok": False,
    }
