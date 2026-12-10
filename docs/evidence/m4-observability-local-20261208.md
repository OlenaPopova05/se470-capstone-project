# M4 local observability smoke test

On 2026-12-08, a fresh local deployment ran the Coordinator, six replicas, Apache Kafka 4.3.2 and Prometheus. All recovery checks used the same deployment and SQLite files.

- After a follower stopped, strict reads returned 503 and a write to its shard returned 201. Restarting the follower restored strict reads.
- A follower paused through its marker while its metrics listener stayed reachable. Its backlog reached one event and returned to zero after the marker was removed.
- A Coordinator request trace could be joined to the leader's Kafka publication and to the follower's application record through the event ID.
- Prometheus rule tests exercised node loss, quorum loss, lag, sparse and unavailable observations, and high-p99 firing and recovery. The Alertmanager configuration passed `amtool check-config`.

Each local YCSB smoke scenario used four threads, 30 warm-up records and 100 measured operations. Prometheus counted 100 successful Coordinator record operations in each measured phase.

| Scenario | Successful READ / CREATE | Client READ p99 (ms) | Client CREATE p99 (ms) |
| --- | --- | --- | --- |
| Insert-only | 0 / 100 | n/a | 68.031 |
| Read-only | 100 / 0 | 44.447 | n/a |
| Read-heavy | 94 / 6 | 40.383 | 71.359 |
| Balanced | 47 / 53 | 39.839 | 48.703 |

The comparable benchmark, calibration on the target infrastructure and Slack delivery remain part of the combined Academy deployment. The local phases finished in under a minute and supplied no complete one-minute calibration windows.
