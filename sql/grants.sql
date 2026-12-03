-- Grants the bundle can't express (catalog level, and the personal dev schema).
-- acc / prd schema grants are code: see targets.<acc|prd>.resources.schemas in databricks.yml.
-- Replace: <nxp-sp> NXP service principal, <deploy-sp> deploy service principal, <you> your cleaned username.

-- Both service principals need to reach the catalog.
GRANT USE CATALOG ON CATALOG `1dp_mfg_sbx` TO `<nxp-sp>`;
GRANT USE CATALOG ON CATALOG `1dp_mfg_sbx` TO `<deploy-sp>`;

-- dev: your own schema. The app reads it as the NXP SP; the job runs as you, so you need nothing extra.
GRANT USE SCHEMA, SELECT ON SCHEMA `1dp_mfg_sbx`.`<you>` TO `<nxp-sp>`;

-- Not SQL (CLI, profile mfg-sbx): the NXP SP queries through the warehouse.
--   databricks permissions update warehouses <warehouse-id> -p mfg-sbx --json \
--     '{"access_control_list":[{"service_principal_name":"<nxp-sp>","permission_level":"CAN_USE"}]}'
-- The app's own SP needs nothing here: the bundle grants it CAN_MANAGE_RUN on the job, READ on the secret
-- scope and CAN_CONNECT_AND_CREATE on Lakebase through its app resources.
