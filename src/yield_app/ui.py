"""Layout and reactivity only: never does math, never builds SQL, never reads files or env."""

import time

import pandas as pd
import plotly.express as px
from shiny import App, reactive, render, ui
from shinywidgets import output_widget, render_widget

import data
import stats
import writeback

DECISIONS = {"approve": "Approve", "reject": "Reject", "more_data": "Needs more data"}


def build_app(settings_dict: dict) -> App:
    app_ui = ui.page_sidebar(
        ui.sidebar(
            ui.input_select("experiment", "Experiment", choices=[]),
            ui.input_selectize("params", "Parameters", choices=[], multiple=True),
            ui.input_action_button("run", "Run split analysis", class_="btn-primary"),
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
                ui.tooltip(
                    ui.input_action_button("save", "Save", disabled=True),
                    "Lakebase writeback arrives on Day 2",
                ),
            ),
        ),
        title="Yield app · split analysis",
    )

    def server(input, output, session):
        summary = reactive.value(pd.DataFrame())
        measurements = reactive.value(pd.DataFrame())
        status_msg = reactive.value("Pick an experiment, then run the analysis.")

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

        @reactive.effect
        @reactive.event(input.run)
        def _run():
            # Day 1: synchronous on purpose. The whole session waits here; Day 2 makes it async.
            t0 = time.perf_counter()
            df = data.load_measurements(settings_dict, input.experiment(), list(input.params()))
            result, _ = stats.run_split_analysis(df, settings_dict)
            measurements.set(df)
            summary.set(result)
            status_msg.set(f"Done in {time.perf_counter() - t0:.1f} s · {len(result)} parameters")

        @render.text
        def status():
            return status_msg()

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
            param, df = selected_param(), measurements()
            if param is None:
                return px.box(title="Run the analysis, then click a row")
            sub = df[(df["test_txt"] == param) & df["result_dbl"].abs().lt(1e5)]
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

        @reactive.effect
        @reactive.event(input.save)
        def _save():
            writeback.save_review(
                settings_dict,
                {
                    "experiment_id": input.experiment(),
                    "test_txt": selected_param(),
                    "decision": input.decision(),
                    "comment": input.comment(),
                    "reviewer": session.http_conn.headers.get("x-forwarded-email"),
                },
            )

    return App(app_ui, server)
