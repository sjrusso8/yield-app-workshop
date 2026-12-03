from types import SimpleNamespace

import pytest

import writeback


class FakeConn:
    def __init__(self, rows=()):
        self.executed, self.rows = [], list(rows)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, query, params=None):
        self.executed.append(params)

    def cursor(self, row_factory=None):
        conn = self

        class Cur:
            def execute(self, query, params=None):
                conn.executed.append(params)

            def fetchall(self):
                return conn.rows

        return Cur()


def test_save_review_inserts_after_ddl(settings_dict):
    conn = FakeConn()
    review = {
        "experiment_id": "EXP-02",
        "test_txt": "VTN",
        "decision": "reject",
        "comment": "shift is real",
        "reviewer": "a@nxp.com",
    }
    writeback.save_review(settings_dict, review, connect=lambda sd: conn)
    assert conn.executed[-1] == ("EXP-02", "VTN", "reject", "shift is real", "a@nxp.com")
    assert conn.executed[:2] == [None, None]  # CREATE SCHEMA / CREATE TABLE IF NOT EXISTS


@pytest.mark.parametrize(
    "bad", [{"experiment_id": "EXP-02", "decision": "maybe"}, {"decision": "approve"}]
)
def test_save_review_rejects_bad_input(settings_dict, bad):
    with pytest.raises(ValueError):
        writeback.save_review(settings_dict, bad, connect=lambda sd: pytest.fail("no connection"))


def test_list_reviews_and_disabled(settings_dict):
    rows = [{"decision": "approve"}]
    assert (
        writeback.list_reviews(settings_dict, "EXP-02", connect=lambda sd: FakeConn(rows)) == rows
    )
    settings_dict["lakebase"]["enabled"] = False
    assert writeback.list_reviews(settings_dict, "EXP-02") == []


def test_token_is_cached_until_near_expiry(settings_dict, monkeypatch):
    monkeypatch.setitem(writeback._token, "value", None)
    calls = []

    def gen(endpoint):
        calls.append(endpoint)
        return SimpleNamespace(token=f"t{len(calls)}")

    w = SimpleNamespace(postgres=SimpleNamespace(generate_database_credential=gen))
    now = [1000.0]
    assert writeback.password(settings_dict, w, clock=lambda: now[0]) == "t1"
    now[0] += 3000  # 50 min later: still valid
    assert writeback.password(settings_dict, w, clock=lambda: now[0]) == "t1"
    now[0] += 400  # inside the 5-minute refresh margin
    assert writeback.password(settings_dict, w, clock=lambda: now[0]) == "t2"
    assert calls[0].endswith("/branches/app/endpoints/primary")
