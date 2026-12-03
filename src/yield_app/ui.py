"""Layout and reactivity only: never does math, never builds SQL, never reads files or env.

cp-0 stub. Demo 4 pulls the finished UI from cp-2:
    git checkout cp-2 -- src/yield_app/ui.py
"""

from shiny import App


def build_app(settings_dict: dict) -> App:
    raise NotImplementedError("Built in Demo 4, part B")
