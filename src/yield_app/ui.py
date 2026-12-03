"""Layout and reactivity only: never does math, never builds SQL, never reads files or env."""

import asyncio
import json
import logging
import time

import pandas as pd
import plotly.express as px
from shiny import App, reactive, render, ui
from shinywidgets import output_widget, render_widget

import data
import runner
import writeback

DECISIONS = {"approve": "Approve", "reject": "Reject", "more_data": "Needs more data"}
log = logging.getLogger("yield_app")


def log_event(event: str, **fields) -> None:
    """One JSON line per event on stdout/stderr: searchable in the Logs tab and /logz."""
    log.info(json.dumps({"event": event, **fields}, default=str))


def build_app(settings_dict: dict) -> App:
    app_ui = ui.page_sidebar(
        ui.sidebar(
            ui.input_select("experiment", "Experiment", choices=[]),
            ui.input_selectize("params", "Parameters", choices=[], multiple=True),
            ui.input_task_button("run", "Run split analysis", label_busy="Running on a job…"),
            ui.output_text("status"),
            width=300,
        ),
        ui.layout_columns(
            ui.value_box("Lots", ui.output_text("vb_lots")),
            ui.value_box("Baseline wafers", ui.output_text("vb_base")),
            ui.value_box("Experiment wafers", ui.output_text("vb_exp")),
            ui.value_box("Yield Δ (exp − base)", ui.output_text("vb_yield")),
            fill=False,
        ),
        ui.layout_columns(
            ui.card(ui.card_header("Results"), ui.output_data_frame("results")),
            ui.card(ui.card_header("Baseline vs experiment"), output_widget("boxplot")),
        ),
        ui.layout_columns(
            ui.card(
                ui.card_header("Yield context"),
                ui.layout_columns(output_widget("pareto"), output_widget("wafer_map")),
            ),
            ui.card(
                ui.card_header("Review decision"),
                ui.input_radio_buttons("decision", None, DECISIONS),
                ui.input_text_area("comment", "Comment"),
                ui.input_action_button("save", "Save review"),
                ui.output_data_frame("reviews"),
            ),
        ),
        title="Yield app · split analysis",
    )

    def server(input, output, session):
        w = runner.client(settings_dict)
        progress = {}  # written by the task, read by the status line; not reactive on purpose

        @reactive.effect
        def _init_choices():
            exps = data.load_experiments(settings_dict)
            ui.update_select(
                "experiment",
                choices=dict(
                    zip(
                        exps["experiment_id"],
                        exps["experiment_id"] + " · " + exps["description"],
                        strict=True,
                    )
                ),
            )
            params = data.load_parameters(settings_dict)
            ui.update_selectize("params", choices=params, selected=params)

        @ui.bind_task_button(button_id="run")
        @reactive.extended_task
        async def analysis(experiment_id: str, user: str | None) -> dict:
            # Day 2: the analysis runs on a Lakeflow Job; this session only waits, without blocking.
            loop = asyncio.get_running_loop()
            run_id = await loop.run_in_executor(
                None, runner.start_run, w, settings_dict, experiment_id
            )
            progress.update(run_id=run_id, life_cycle="PENDING")
            final = await runner.wait_for_run(w.jobs.get_run, run_id, progress=progress)
            log_event(
                "run_finished",
                run_id=run_id,
                experiment_id=experiment_id,
                user=user,
                result=final["result"],
                duration_s=round(time.monotonic() - progress["started"], 1),
            )
            return {"experiment_id": experiment_id, **final}

        @reactive.effect
        @reactive.event(input.run)
        def _run():
            progress.clear()
            progress["started"] = time.monotonic()
            user = session.http_conn.headers.get("x-forwarded-email")
            log_event("run_requested", experiment_id=input.experiment(), user=user)
            analysis(input.experiment(), user)  # inputs go in as arguments, never read in the task

        @reactive.calc
        def context():
            req_exp = input.experiment()
            return data.load_yield_context(settings_dict, req_exp) if req_exp else None

        def split_row(split: str) -> pd.Series | None:
            ctx = context()
            if ctx is None:
                return None
            rows = ctx["summary"].set_index("split")
            return rows.loc[split] if split in rows.index else None

        @render.text
        def vb_lots():
            ctx = context()
            return "–" if ctx is None else str(int(ctx["summary"]["lots"].max()))

        @render.text
        def vb_base():
            row = split_row("baseline")
            return "–" if row is None else str(int(row["wafers"]))

        @render.text
        def vb_exp():
            row = split_row("experiment")
            return "–" if row is None else str(int(row["wafers"]))

        @render.text
        def vb_yield():
            base, exp = split_row("baseline"), split_row("experiment")
            if base is None or exp is None:
                return "–"
            return f"{(exp['yield'] - base['yield']) * 100:+.1f} pts"

        @render.text
        def status():
            state = analysis.status()
            if state == "running":
                reactive.invalidate_later(1)
                elapsed = time.monotonic() - progress.get("started", time.monotonic())
                life = progress.get("life_cycle", "STARTING")
                return f"{life} · {elapsed:.0f} s · run {progress.get('run_id', '…')}"
            if state == "success":
                r = analysis.result()
                return f"{r['result']} · {r['experiment_id']} · run {r['run_id']}"
            if state == "error":
                return (
                    "The run failed to start or finish: check the Logs tab and the job's run page."
                )
            return "Pick an experiment, then run the analysis."

        @reactive.calc
        def summary() -> pd.DataFrame:
            if analysis.status() != "success" or not analysis.result()["ok"]:
                return pd.DataFrame()
            r = analysis.result()
            return data.load_results(settings_dict, r["experiment_id"], r["run_id"])

        @render.data_frame
        def results():
            df = summary()
            if df.empty:
                return pd.DataFrame()
            cols = [
                "test_txt",
                "mean_diff",
                "s0_baseline",
                "s0_experiment",
                "eq_pval",
                "eq_fail",
                "distribution_experiment",
                "outlier_flag",
                "stddev_flag",
            ]
            return render.DataGrid(df[cols].round(4), selection_mode="row")

        def selected_param() -> str | None:
            df, rows = summary(), results.cell_selection()["rows"]
            return df.iloc[rows[0]]["test_txt"] if rows and not df.empty else None

        @render_widget
        def boxplot():
            param = selected_param()
            if param is None:
                return px.box(title="Run the analysis, then click a row")
            df = data.load_measurements(settings_dict, analysis.result()["experiment_id"], [param])
            sub = df[df["result_dbl"].abs().lt(1e5)]
            return px.box(
                sub, x="split", y="result_dbl", color="split", points="outliers", title=param
            )

        @render_widget
        def pareto():
            ctx = context()
            if ctx is None:
                return px.bar(title="Fail bins")
            bins = ctx["pareto"].astype({"hard_bin": str})
            return px.bar(bins, x="hard_bin", y="n", title="Fail bins")

        @render_widget
        def wafer_map():
            ctx = context()
            if ctx is None or ctx["wafer_map"].empty:
                return px.scatter(title="Worst wafer")
            wm = ctx["wafer_map"]
            wm = wm.assign(result=wm["passed"].map({True: "pass", False: "fail"}))
            title = f"Worst wafer {wm['lot_id'].iat[0]}/{wm['wafer_id'].iat[0]}"
            fig = px.scatter(
                wm,
                x="die_x",
                y="die_y",
                color="result",
                title=title,
                color_discrete_map={"pass": "seagreen", "fail": "firebrick"},
            )
            fig.update_yaxes(scaleanchor="x")
            return fig

        saved = reactive.value(0)

        @render.data_frame
        def reviews():
            saved()  # re-read after each save
            if not input.experiment():
                return pd.DataFrame()
            return pd.DataFrame(writeback.list_reviews(settings_dict, input.experiment()))

        @reactive.effect
        @reactive.event(input.save)
        def _save():
            review = {
                "experiment_id": input.experiment(),
                "test_txt": selected_param(),
                "decision": input.decision(),
                "comment": input.comment(),
                "reviewer": session.http_conn.headers.get("x-forwarded-email"),
            }
            try:
                writeback.save_review(settings_dict, review)
            except Exception as exc:  # show it; the Logs tab has the traceback
                ui.notification_show(f"Review not saved: {exc}", type="error")
                raise
            log_event(
                "review_saved", **{k: review[k] for k in ("experiment_id", "decision", "reviewer")}
            )
            ui.notification_show("Review saved to Lakebase")
            saved.set(saved() + 1)

    return App(app_ui, server)
