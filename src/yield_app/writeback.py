"""Review decisions in Lakebase Postgres. The only module that touches Lakebase.

Connects as the app's own service principal. PGHOST / PGDATABASE / PGUSER come from the
app's postgres resource, and libpq reads them from the environment. The password is a
Lakebase OAuth token from generate_database_credential; it lasts 60 minutes, so it's
refreshed a few minutes early.
"""

import time

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

import runner

DECISIONS = ("approve", "reject", "more_data")
TOKEN_LIFETIME_S, REFRESH_MARGIN_S = 3600, 300
_token = {"value": None, "expires": 0.0}


def endpoint(settings_dict: dict) -> str:
    lb = settings_dict["lakebase"]
    return f"projects/{lb['project']}/branches/{lb['branch']}/endpoints/{lb['endpoint']}"


def password(settings_dict: dict, w=None, clock=time.time) -> str:
    if _token["value"] and clock() < _token["expires"] - REFRESH_MARGIN_S:
        return _token["value"]
    w = w or runner.client(settings_dict)  # the app SP in the app, your CLI profile locally
    cred = w.postgres.generate_database_credential(endpoint=endpoint(settings_dict))
    _token.update(value=cred.token, expires=clock() + TOKEN_LIFETIME_S)
    return cred.token


def connect(settings_dict: dict):
    return psycopg.connect(password=password(settings_dict))  # host/db/user from PG* env vars


def _table(settings_dict: dict) -> sql.Composed:
    lb = settings_dict["lakebase"]
    return sql.SQL("{}.{}").format(sql.Identifier(lb["schema"]), sql.Identifier(lb["table"]))


def _ensure_table(conn, settings_dict: dict) -> None:
    schema = sql.Identifier(settings_dict["lakebase"]["schema"])
    conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(schema))
    conn.execute(
        sql.SQL(
            "CREATE TABLE IF NOT EXISTS {} ("
            " review_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,"
            " experiment_id text NOT NULL,"
            " test_txt text,"
            " decision text NOT NULL CHECK (decision IN ('approve', 'reject', 'more_data')),"
            " comment text,"
            " reviewer text,"
            " created_at timestamptz NOT NULL DEFAULT now())"
        ).format(_table(settings_dict))
    )


def save_review(settings_dict: dict, review: dict, connect=connect) -> None:
    """review = {experiment_id, test_txt, decision, comment, reviewer}."""
    if not settings_dict["lakebase"]["enabled"]:
        raise NotImplementedError("Lakebase writeback is disabled in config.yaml")
    if review.get("decision") not in DECISIONS or not review.get("experiment_id"):
        raise ValueError(f"invalid review: {review!r}")
    with connect(settings_dict) as conn:  # commits on exit
        _ensure_table(conn, settings_dict)
        conn.execute(
            sql.SQL(
                "INSERT INTO {} (experiment_id, test_txt, decision, comment, reviewer)"
                " VALUES (%s, %s, %s, %s, %s)"
            ).format(_table(settings_dict)),
            (
                review["experiment_id"],
                review.get("test_txt"),
                review["decision"],
                (review.get("comment") or "")[:2000],
                review.get("reviewer"),
            ),
        )


def list_reviews(settings_dict: dict, experiment_id: str, connect=connect) -> list[dict]:
    if not settings_dict["lakebase"]["enabled"]:
        return []
    with connect(settings_dict) as conn:
        _ensure_table(conn, settings_dict)
        cur = conn.cursor(row_factory=dict_row)
        cur.execute(
            sql.SQL(
                "SELECT created_at, test_txt, decision, comment, reviewer FROM {}"
                " WHERE experiment_id = %s ORDER BY created_at DESC LIMIT 50"
            ).format(_table(settings_dict)),
            (experiment_id,),
        )
        return cur.fetchall()
