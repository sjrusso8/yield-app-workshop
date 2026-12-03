"""Review decisions. The only module that will touch Lakebase.

Day 1: the interface only (lakebase.enabled is false, and the UI disables Save).
Day 2: a Lakebase Postgres table, settings_dict["lakebase"]["table"]
       (review_id, experiment_id, test_txt, decision, comment, reviewer, created_at).
"""


def save_review(settings_dict: dict, review: dict) -> None:
    """review = {experiment_id, test_txt, decision, comment, reviewer}."""
    if not settings_dict["lakebase"]["enabled"]:
        raise NotImplementedError("Lakebase writeback arrives on Day 2")
    raise NotImplementedError("Day 2: insert into Lakebase")


def list_reviews(settings_dict: dict, experiment_id: str) -> list[dict]:
    if not settings_dict["lakebase"]["enabled"]:
        return []
    raise NotImplementedError("Day 2: select from Lakebase")
