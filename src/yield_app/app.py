"""Entry point: `shiny run app.py`. Loads settings_dict once and builds the app."""

import logging

from settings import load_settings
from ui import build_app

logging.basicConfig(level=logging.INFO)
settings_dict = load_settings()
app = build_app(settings_dict)
