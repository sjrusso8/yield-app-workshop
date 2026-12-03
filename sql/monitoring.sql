-- Monitoring the yield app from system tables. App logs vanish when the app stops; these don't.
-- Column names follow the system-table docs; check them in your workspace before the demo.

-- 1. Who did what to the app: deploys, starts/stops, permission changes (last 7 days)
SELECT event_time, user_identity.email AS actor, action_name, request_params, response.status_code
FROM system.access.audit
WHERE service_name = 'apps'
  AND event_date >= current_date() - INTERVAL 7 DAYS
ORDER BY event_time DESC
LIMIT 100;

-- 2. What the app costs per day
SELECT usage_date, usage_metadata.app_name, sum(usage_quantity) AS dbus
FROM system.billing.usage
WHERE billing_origin_product = 'APPS'
  AND usage_metadata.app_name LIKE '%yield-app%'
GROUP BY ALL
ORDER BY usage_date DESC;

-- 3. Every async run the app started: result and duration
SELECT r.period_start_time, r.run_id, r.result_state,
       timestampdiff(SECOND, r.period_start_time, r.period_end_time) AS duration_s
FROM system.lakeflow.job_run_timeline AS r
JOIN (SELECT DISTINCT workspace_id, job_id, name FROM system.lakeflow.jobs) AS j
  USING (workspace_id, job_id)
WHERE j.name LIKE '%yield-stats%'
ORDER BY r.period_start_time DESC
LIMIT 50;
