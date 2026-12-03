from shiny import App

import ui


def test_app_builds(settings_dict):
    assert isinstance(ui.build_app(settings_dict), App)
