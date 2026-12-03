# CI/CD: what a GitLab runner would do

This repo deliberately has no `.gitlab-ci.yml`. On Day 2 the instructor runs the same commands by hand. This page is
the contract a real pipeline would follow.

## Branches → targets (Day 1 branch model)

| Event | Runner job | Target |
| --- | --- | --- |
| Merge request opened or updated | `ruff` + `pytest` + `bundle validate -t acc` | none (checks only) |
| Merge to `main` | deploy and run | `acc` (dev stays personal, `[dev <user>]`) |
| Release merged or cherry-picked into `production`, tagged `vX.Y.Z` | deploy and run | `prd` |

## Identity

The runner signs in as the **deploy service principal**, which is also prd's `run_as`. With GitLab OIDC
(workload identity federation) no Databricks secret is stored in GitLab:

```yaml
variables:
  DATABRICKS_AUTH_TYPE: env-oidc
  DATABRICKS_HOST: $DATABRICKS_HOST
  DATABRICKS_CLIENT_ID: $DEPLOY_SP_CLIENT_ID     # the SP's application id, not a secret
id_tokens:
  DATABRICKS_OIDC_TOKEN:
    aud: $DATABRICKS_ACCOUNT_ID
```

This needs a federation policy on the service principal (account admin), with NXP's self-managed GitLab issuer URL.
The fallback is OAuth M2M with `DATABRICKS_CLIENT_SECRET` as a masked, protected variable, which falls under the
90-day rotation rule.

## The commands, per stage

Run these by hand to show what the runner does. `-p deploy-sp` is a CLI profile that signs in as the deploy service
principal.

```bash
# merge request: checks
uv sync && uv run ruff check && uv run pytest
databricks bundle validate -t acc -p deploy-sp

# merge to main: acceptance
databricks bundle deploy -t acc -p deploy-sp
databricks bundle run yield_app -t acc -p deploy-sp
databricks bundle summary -t acc -p deploy-sp

# release: production (from the production branch; mode: production checks this)
git switch production
databricks bundle validate -t prd -p deploy-sp
databricks bundle deploy -t prd -p deploy-sp
databricks bundle run yield_app -t prd -p deploy-sp
```

Why `-p deploy-sp` for prd: the bundle sets `run_as` to the deploy service principal. When the deployer isn't the
`run_as` identity, bundles only support jobs and pipelines, and this bundle also holds an app and Lakebase. So prd is
always deployed *as* that service principal, exactly as the runner would.
