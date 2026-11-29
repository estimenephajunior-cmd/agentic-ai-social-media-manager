# Activity, delivery alerts, and reporting

Activity combines post and reply status, reply attempts, generation requests, agent actions, and account security events. Filter by Page, agent, event type, status, or date. Page and agent selections also carry over to recommendations and exports. Use Content Studio or Comments to record the outcome of an uncertain delivery after checking Facebook.

Delivery and generation alerts come from durable post, reply, job, and credential state. Acknowledgement is stored per account. The same incident keeps its acknowledgement until its state or attempt changes. A Page connection alert appears after a structured Facebook response rejects the token or session. Reconnecting clears it. Supported inputs cannot determine in advance when Facebook will reject a token. [Meta Graph API error handling](https://developers.facebook.com/docs/graph-api/guides/error-handling)

Periodic workers record a heartbeat in PostgreSQL. Activity shows alerts when a previously observed heartbeat becomes stale and the account has relevant active agents or pending generation jobs. Thresholds allow time for normal worker execution. Missing initial telemetry never implies a confirmed outage. Check stalled jobs and deployment health when diagnosing a new worker that has never reported. An updated heartbeat resolves the stale alert.

Recommendations compare each published post's latest measured snapshot within the selected time window. Each format needs at least three posts with positive impressions. Engagement rate is the arithmetic mean of the individual post ratios. Review the sample size and time window before acting on a recommendation.

| API | Query parameters and behavior |
| --- | --- |
| `GET /operations/filters` | Returns owned Page and agent choices for the filter controls. |
| `GET /operations/activity` | `page_id`, `agent_id`, `kind`, `status`, `from_iso`, `to_iso`, `limit`, and `offset`. Results order by event time descending with a stable ID tie-breaker. |
| `GET /operations/alerts` | The activity filters plus `unacknowledged_only=true` to list active unacknowledged alerts. |
| `POST /operations/alerts/{id}/acknowledge` | Records acknowledgement for the authenticated account. Use the full ID from the alerts response. |
| `GET /operations/recommendations` | `page_id`, `agent_id`, and `days` from 1 to 365. Returns the sample requirement and time window. |
| `GET /operations/export.csv` | `page_id`, `agent_id`, `status`, `from_iso`, and `to_iso`. Set `include_metadata=true` to append the snapshot timestamp, account timezone, report filters, and metric definitions to the original columns. |

Date filters accept ISO 8601 values with an explicit UTC offset. `from_iso` is inclusive and `to_iso` is exclusive. Activity uses the event's time. Reports use the published timestamp for published posts and the scheduled timestamp for other scheduled posts. Exported metrics are the latest stored snapshot for each included post. Older clients retain UTC timestamps and the original column layout. Exports with metadata use the account timezone for per-row timestamps. An empty metric column indicates that no value was available. The engagement rate CSV column is `(likes + comments + shares) / impressions`. A ratio of `0.1` is 10%.
