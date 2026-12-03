WITH eligible AS (
 SELECT repo_name, count() AS opens,
        countIf(created_at < '2025-04-01') AS q1,
        countIf(created_at >= '2025-04-01' AND created_at < '2025-07-01') AS q2,
        countIf(created_at >= '2025-07-01' AND created_at < '2025-10-01') AS q3,
        countIf(created_at >= '2025-10-01' AND created_at < '2026-01-01') AS q4,
        countIf(created_at >= '2026-01-01' AND created_at < '2026-04-01') AS q5,
        countIf(created_at >= '2026-04-01' AND created_at < '2026-07-01') AS q6,
        countIf(created_at >= '2026-07-01' AND created_at < '2026-10-01') AS q7
 FROM github_events
 WHERE event_type='IssuesEvent' AND action='opened'
 AND created_at >= '2025-01-01' AND created_at < '2026-10-28'
 AND lower(repo_name) NOT IN ('denoland/deno','golang/go','ollama/ollama','open-webui/open-webui')
 GROUP BY repo_name
 HAVING arrayCount(x -> x>=3,[q1,q2,q3,q4,q5,q6,q7])>=6
)
SELECT repo_name,opens,multiIf(opens<250,'small',opens<1000,'medium','large') AS band,
       q1,q2,q3,q4,q5,q6,q7
FROM eligible
ORDER BY band,cityHash64(concat('issue-politeness-20261201/',repo_name)),repo_name
LIMIT 500 BY band
FORMAT TSVWithNames
