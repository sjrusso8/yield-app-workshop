import pytest

from settings import CONFIG_PATH, clean_username, load_settings


@pytest.mark.parametrize(
    ("user_name", "expected"),
    [
        ("Steven.Russo@nxp.com", "steven_russo"),
        ("anne-marie.o'neil@nxp.com", "anne_marie_o_neil"),
        ("1st.user@nxp.com", "u_1st_user"),
        ("steven_russo", "steven_russo"),
    ],
)
def test_clean_username(user_name, expected):
    assert clean_username(user_name) == expected


def test_local_defaults_to_cleaned_username():
    s = load_settings(env={}, current_user=lambda profile: "Steven.Russo@nxp.com")
    assert s["env_name"] == "local"
    assert s["data"]["catalog"] == "1dp_mfg_sbx"
    assert s["data"]["schema"] == "steven_russo"


def test_env_vars_win():
    env = {"YIELD_CATALOG": "other_cat", "YIELD_SCHEMA": "Shared.Schema"}
    s = load_settings(env=env, current_user=lambda profile: pytest.fail("should not be called"))
    assert (s["data"]["catalog"], s["data"]["schema"]) == ("other_cat", "shared_schema")


def test_app_without_schema_fails_clearly():
    with pytest.raises(RuntimeError, match="service principal"):
        load_settings(env={"DATABRICKS_APP_NAME": "yield-app-dev"})


def test_app_with_schema_in_config(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(CONFIG_PATH.read_text().replace("schema: null", "schema: steven_russo", 1))
    s = load_settings(path=cfg, env={"DATABRICKS_APP_NAME": "yield-app-dev"})
    assert s["env_name"] == "app"
    assert s["data"]["schema"] == "steven_russo"


def test_deployed_app_picks_its_target_from_its_name():
    s = load_settings(env={"DATABRICKS_APP_NAME": "yield-app-acc"})
    assert s["target"] == "acc"
    assert s["data"]["schema"] == "yield_app_acc"
    assert s["lakebase"]["project"] == "yield-app-acc"


def test_env_var_still_beats_target_override():
    s = load_settings(env={"DATABRICKS_APP_NAME": "yield-app-prd", "YIELD_SCHEMA": "other"})
    assert (s["target"], s["data"]["schema"]) == ("prd", "other")


def test_local_defaults_to_dev_target():
    s = load_settings(env={}, current_user=lambda profile: "a.b@nxp.com")
    assert s["target"] == "dev" and s["data"]["schema"] == "a_b"
