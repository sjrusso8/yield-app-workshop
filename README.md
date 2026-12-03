# yield-app

This is the workshop app: a scaled-down **CAB split analysis** in Python Shiny, running on Databricks Apps.

You pick a split experiment, and the app compares baseline wafers against experimental wafers. It runs eight
robust-statistics steps (`src/yield_app/stats.py`) and shows the yield context.

On Day 1 the app is a monolith **on purpose**: **Run split analysis** blocks the page for several seconds. Day 2 fixes
that.

```
databricks.yml / resources/      the bundle (cp-3)
src/yield_app/                   the app: settings.py, data.py, stats.py, ui.py, writeback.py, app.py
notebooks/00_generate_data.py    builds your three tables with dbldatagen
notebooks/explore.ipynb          the pipeline step by step (breakpoint demo)
tests/                           pytest: settings, stats, app, and one Databricks Connect test
```

Fell behind? Run `git stash && git checkout cp-<n>` and carry on. Every step is a branch (`cp-0` … `cp-8`), so the
Databricks Git folder's branch picker can switch to it too.

`uv.lock` isn't in the repo: run `uv lock && uv sync` once after cloning, so it resolves against your own package index.

---

## cp-0 → cp-1: tooling and data

```bash
./install_tool.sh --all                   # Databricks CLI, uv, Python 3.12 (+ Genie Code CLI, VS Code extension)
databricks --version                      # 1.0.0 or later
databricks auth login --host <1dp-mfg-sbx host> --profile mfg-sbx
# add this line under [mfg-sbx] in ~/.databrickscfg:
#   serverless_compute_id = auto
uv lock && uv sync                        # resolves against your package index, then creates .venv/ (Python 3.12)
```

1. **Generate your data.** Run `notebooks/00_generate_data.py` on serverless. It writes to
   `` `1dp_mfg_sbx`.<your cleaned username> ``, for example `steven_russo`.
2. **Point at a warehouse** for local runs: set `sql_warehouse.http_path` in `src/yield_app/config.yaml`.

```bash
uv run ruff check
uv run pytest            # includes test_data_connect.py, which reads your table on serverless
```

## cp-1 → cp-2: the monolith, locally

```bash
uv run pytest
uv run shiny run src/yield_app/app.py     # http://localhost:8000
```

Pick `EXP-02`, then click **Run split analysis**:
- The page freezes for a few seconds.
- `VTN` and `IDSAT_N` then fail the equivalence test.
- `RSH_POLY` is flagged for outliers.

## cp-2 → cp-3: deploy to dev

1. **Set your schema in `config.yaml`:** `data.schema: <your cleaned username>`. The deployed app runs as a
   service principal, so it can't work out your username itself.
2. **Create the secret the app queries with.** In production the app reads Unity Catalog as the NXP service
   principal. In the workshop, your own personal access token stands in for that principal's credential. Put it in
   a workspace secret scope named after you:
   ```bash
   databricks secrets create-scope yield-app-<you> -p mfg-sbx
   databricks tokens create --comment "yield-app workshop" --lifetime-seconds 604800 -p mfg-sbx  # copy token_value
   databricks secrets put-secret yield-app-<you> nxp-sp-token -p mfg-sbx                        # paste it at the prompt
   ```
   `<you>` is the name in your `[dev <you>]` prefix, usually the same as your cleaned username. The bundle grants the
   app's service principal `READ` on the scope (`resources/yield_app.app.yml`).
3. **Fill in the placeholders:**
   - `databricks.yml`: workspace `host`
   - `app.yaml`: `DATABRICKS_WAREHOUSE_ID`, a warehouse your token can use. It's hard-coded because the app has no
     warehouse resource: whoever deploys the app can't grant the app's service principal access to it.

```bash
databricks bundle validate -t dev
databricks bundle deploy -t dev           # uploads; doesn't start the app
databricks bundle run yield_app -t dev    # starts it
databricks bundle summary -t dev          # the app URL
```

Your app appears as **`[dev <you>] yield-app-dev`**.

**Grants.** The token's owner (you, in the workshop) needs `SELECT` on your tables and `CAN_USE` on the warehouse.
The app's own service principal only reads the secret, and the bundle grants that.

## Settings

`src/yield_app/config.yaml` is loaded once into `settings_dict` by `settings.load_settings()`.

**Catalog and schema:** the env vars `YIELD_CATALOG` / `YIELD_SCHEMA` win, then `config.yaml`, then (locally) your
cleaned username.

**Tuning:** `statistical_analysis.bootstrap.n_boot` sets how slow **Run split analysis** is (about 4 s on a laptop at
2000).

---

# Day 2

Day 2 takes the monolith apart. Each step is a branch: `git checkout cp-<n>`.

| Branch | What changes |
| --- | --- |
| `cp-4` | The split analysis runs as the `yield_stats` Lakeflow Job and writes `split_results` |
| `cp-5` | The app starts the job and polls it without blocking (`@reactive.extended_task`) |
| `cp-6` | Review decisions are written to Lakebase Postgres |
| `cp-7` | `acc` and `prd` targets: the same bundle, promoted |
| `cp-8` | Least-privilege permissions and grants, structured logs, monitoring queries |

## cp-3 → cp-4: the job

`src/jobs/yield_stats.py` calls `stats.run_split_analysis` unchanged and appends the results to
`split_results` / `split_results_details`. Set `schema` in `databricks.yml` to your cleaned username, then:

```bash
databricks bundle deploy -t dev
databricks bundle run yield_stats -t dev --params experiment_id=EXP-02
```

The results are in `` `1dp_mfg_sbx`.<you>.split_results ``, one row per parameter per run.

## cp-4 → cp-5: keep the app responsive

The app no longer runs the analysis itself. **Run split analysis** starts the `yield_stats` job
(`runner.start_run`) and polls it in an `@reactive.extended_task`, so the rest of the page keeps working.
The app's own service principal gets `CAN_MANAGE_RUN` on the job through its `yield-stats-job` resource, and the job id
arrives as `YIELD_STATS_JOB_ID`.

```bash
databricks bundle deploy -t dev && databricks bundle run yield_app -t dev
```

Locally, set `jobs.yield_stats_id` in `config.yaml` (from `databricks bundle summary -t dev`).

## cp-5 → cp-6: write back to Lakebase

`resources/lakebase.yml` defines a Lakebase project, a branch `app`, an autoscaling endpoint, a database, and the
no-login role `yield_app_owner` that owns it (bundle support for Lakebase is Beta). The app attaches it as its `reviews-db` resource. `writeback.py` connects as the
app's own service principal, and the table `yield_app.split_reviews` is created on first use.

Set the same project id in **two** places: `lakebase_project` in `databricks.yml` and `lakebase.project` in
`config.yaml`, for example `yield-app-dev-steven-russo`. Then:

```bash
databricks bundle deploy -t dev && databricks bundle run yield_app -t dev
```

## cp-6 → cp-7: promote dev → acc → prd

`databricks.yml` now has three targets in the same workspace. They differ only by names (`yield-app-<target>`),
schemas (`yield_app_acc`, `yield_app_prd`) and Lakebase projects. The deployed app reads its own target from its name
and takes that target's values from `config.yaml`'s `targets` block.

- **`prd`** uses `mode: production`. It runs as the deploy service principal (`run_as`), lives under a fixed
  `root_path`, and deploys only from the `production` branch.
- **There is no CI file.** `docs/ci_cd.md` lists what a GitLab runner would run, stage by stage.

## cp-7 → cp-8: secure and monitor

- **Who can open the app:** `permissions` on the app resource gives the attendees group `CAN_USE`.
- **Least privilege as code:** the `acc` / `prd` schemas and their grants are bundle resources. The NXP service
  principal reads; the deploy service principal writes `split_results`. The catalog-level grants are in
  `sql/grants.sql`.
- **Logs:** the app writes one JSON line per event (`run_requested`, `run_finished`, `review_saved`). Find them in
  the app's **Logs** tab, at `<app url>/logz`, or with `databricks apps logs yield-app-dev`.
- **History that lasts:** the Jobs UI shows every async run, and `sql/monitoring.sql` has audit, cost and run-history
  queries.

Fill in `nxp_sp_id` and `deploy_sp_id` in `databricks.yml` before deploying `acc` or `prd`.
