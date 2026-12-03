"""Load config.yaml into one plain dict, settings_dict, and resolve catalog / schema."""

import os
import re
from pathlib import Path

import yaml

CONFIG_PATH = Path(__file__).with_name("config.yaml")


def clean_username(user_name: str) -> str:
    """`Steven.Russo@nxp.com` -> `steven_russo`. Safe to use as a Unity Catalog schema name."""
    local = user_name.split("@", 1)[0].lower()
    cleaned = re.sub(r"[^a-z0-9]+", "_", local).strip("_")
    return f"u_{cleaned}" if cleaned[:1].isdigit() else cleaned


def current_user_name(profile: str | None) -> str:
    from databricks.sdk import WorkspaceClient

    # In a Databricks notebook there is no CLI profile: use the notebook's own auth.
    on_databricks = "DATABRICKS_RUNTIME_VERSION" in os.environ
    use_profile = profile and not on_databricks
    client = WorkspaceClient(profile=profile) if use_profile else WorkspaceClient()
    return client.current_user.me().user_name


def load_settings(path=CONFIG_PATH, env=None, current_user=current_user_name) -> dict:
    env = os.environ if env is None else env
    with open(path) as f:
        settings_dict = yaml.safe_load(f)

    env_name = "app" if env.get("DATABRICKS_APP_NAME") else "local"
    settings_dict["env_name"] = env_name
    settings_dict["env"] = settings_dict["environments"][env_name]

    # Day 2: one bundle, three targets. The app's name ends in its target (yield-app-acc), so the
    # deployed app picks its own per-target values from config.yaml's targets block.
    app_name = env.get("DATABRICKS_APP_NAME", "")
    target = app_name.rsplit("-", 1)[-1] if app_name else env.get("YIELD_TARGET", "dev")
    settings_dict["target"] = target
    for section, values in (settings_dict.get("targets", {}).get(target) or {}).items():
        settings_dict[section].update(values)

    data = settings_dict["data"]
    data["catalog"] = env.get("YIELD_CATALOG") or data["catalog"]
    schema = env.get("YIELD_SCHEMA") or data.get("schema")
    if not schema:
        if env_name == "app":
            raise RuntimeError(
                "No schema for the deployed app: set data.schema in config.yaml (or YIELD_SCHEMA). "
                "Inside the app the current user is a service principal, not you."
            )
        schema = current_user(settings_dict["env"]["profile"])
    data["schema"] = clean_username(schema)
    return settings_dict
