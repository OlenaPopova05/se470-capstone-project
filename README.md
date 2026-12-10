# SE470 Cloud Architectures Capstone

A small key-value store built in stages for the Cloud Architectures capstone.

## Milestone 5

M5 adds p99-driven scaling between two and three logical shards. The Coordinator moves only changed-owner keys and keeps the old quorum serving reads during transfer. The ops agent correlates alerts with metrics and proposes actions through its read-only CLI. Each Coordinator and replica exposes its deployed build revision.

- Start the local Kafka broker, monitoring stack, Coordinator and replica controller with the [local scaling guide](infra/monitoring/README.md#local-milestone-5-scaling). Verify the full cycle, pinned threshold rules and monitoring output with the local integration tests.
- Use the same YCSB binding to repeat the M2 baseline and compare fixed and autoscaling runs. The [M5 benchmark guide](benchmark/ycsb/README.md#milestone-5-benchmark) gives the workload, timeline format and rehearsal command.
- Use the [delivery and defense runbook](docs/milestone-5-runbook.md) for the final AWS Academy session. It covers the scoped host D executor, boot verification, the demo sequence and evidence before teardown. The [AI design critique](docs/evidence/m5-design-review.md) records three decisions to discuss at the defense.

## Milestone 4

M4 adds deterministic last-write-wins conflict resolution, metrics and trace-linked logs, a monitoring stack with Slack notifications, and local MCP access with per-table permissions. The Coordinator still routes records to the owning shard. SQLite retains state and checkpoints across process restarts, and followers catch up from Kafka within the deployment. Each Academy session starts with empty databases and Kafka logs. See the [M4 design](openspec/operate-replicated-store/design.md) and [architectural decisions](docs/adr/README.md).

- **Local startup and verification** — Follow the [replicated cluster setup](config/README.md) with fresh replica databases and Kafka storage for M4. Start the monitoring stack and verify requests, quorum, lag and traces with the [monitoring guide](infra/monitoring/README.md). The [MCP guide](docs/mcp-access.md) covers the operator-owned profiles, bundled client and Codex agent.
- **AWS Academy** — Run the `Deploy replicated store to AWS Academy` workflow with M4 monitoring enabled and the configured Academy credentials, EC2 key pair and Slack secret. Use the SSH tunnel and verification steps in the [monitoring guide](infra/monitoring/README.md#aws-academy). Keep private keys and webhook URLs in operator-controlled storage.
- **Recovery and teardown** — A stopped follower resumes from its persisted checkpoint when restarted. A fresh follower can rebuild from complete Kafka history retained in the current deployment. Capture benchmark, alert and MCP evidence before ending the session. After verification, delete the application stack first, then the network stack. The artifact stack can be removed when its versioned bucket is empty. See the [deployment guide](infra/application/README-m3.md) and [M4 checklist](openspec/operate-replicated-store/tasks.md).
- **Defense** — The [AI architecture review transcript](docs/evidence/m4-design-review.md) records three findings with draft responses and code locations for the walkthrough.

## Current Milestone 2 status

The Coordinator supports single-node and sharded modes with FastAPI and Uvicorn. It registers logical tables and supports create-only PUT, GET, HEAD, and idempotent DELETE for records. In sharded mode, two or more shard processes store records and the Coordinator routes requests with consistent hashing. All tables and records are in memory and disappear when their processes exit. CloudFormation templates are in `infra/`, and a GitHub Actions deployment workflow is in `.github/workflows/`. The two-shard AWS deployment passed CRUD checks, and the [Milestone 2 YCSB baseline](benchmark/ycsb/README.md) has been captured.

The API contract is in `openapi.yaml`. The Milestone 2 proposal, design, scenarios, and task checklist are in `openspec/implement-sharded-store/`.

Compared with Milestone 1's network and IAM templates, Milestone 2 adds the Coordinator and shard services, the application and artifact stacks, and the GitHub Actions deployment. See the [AWS deployment and verification guide](infra/application/README.md) and the [YCSB reproduction guide](benchmark/ycsb/README.md). Current limitations include in-memory data loss on restart and no shard rebalancing after records have been written.

## Run the single-node Coordinator

Requires Python 3.11 or newer. Install the runtime dependencies in a virtual environment:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Start the API:

```sh
# Terminal 1: start the Coordinator with its local in-memory record store.
STORAGE_MODE=single-node .venv/bin/python -m kvstore
```

The default mode is `single-node`, and the default address is `127.0.0.1:8080`. `HOST` and `PORT` can change the bind address and port. FastAPI generates `/docs` from the routes implemented by each service. The checked-in `openapi.yaml` is the full Milestone 2 target contract.

In another terminal, run these requests in order. The comments show the expected status:

```sh
# 1. Check that the Coordinator responds: 200 OK.
curl -i http://127.0.0.1:8080/health

# 2. Register the logical users table: 201 Created.
#    partition_key names the key attribute; actual keys come from record URLs.
curl -i -X POST http://127.0.0.1:8080/tables \
  -H 'Content-Type: application/json' \
  -d '{"table_name":"users","partition_key":"user_id"}'

# 3. Create users/123 in the Coordinator's local dictionary: 201 Created.
curl -i -X PUT http://127.0.0.1:8080/tables/users/records/123 \
  -H 'Content-Type: application/json' \
  -d '{"value":{"name":"Anna"}}'

# 4. Read the record: 200 OK with its JSON value.
curl -i http://127.0.0.1:8080/tables/users/records/123

# 5. Check whether it exists: 200 OK with headers but no response body.
curl -I http://127.0.0.1:8080/tables/users/records/123

# 6. Try to CREATE the same key again: 409 Conflict; Anna is not overwritten.
curl -i -X PUT http://127.0.0.1:8080/tables/users/records/123 \
  -H 'Content-Type: application/json' \
  -d '{"value":{"name":"Changed"}}'

# 7. Delete the record: 204 No Content.
curl -i -X DELETE http://127.0.0.1:8080/tables/users/records/123

# 8. Confirm it is absent: GET and HEAD return 404; another DELETE still returns 204.
curl -i http://127.0.0.1:8080/tables/users/records/123
curl -I http://127.0.0.1:8080/tables/users/records/123
curl -i -X DELETE http://127.0.0.1:8080/tables/users/records/123
```

`table_name` must match `^[A-Za-z][A-Za-z0-9_-]*$`; a record `key` must match `^[A-Za-z0-9_-]+$`. A `value` may be any JSON value, including `null`. An unknown table returns `404`; a duplicate table or record returns `409`.

## Run with two shards locally

Stop any earlier Coordinator or shard processes, then start three fresh processes in separate terminals, in this order:

```sh
# Terminal 1: start the Coordinator in sharded mode on port 8080.
STORAGE_MODE=sharded .venv/bin/python -m kvstore
```

```sh
# Terminal 2: start shard-1 on port 8081; it registers with the Coordinator.
SHARD_ID=shard-1 PORT=8081 .venv/bin/python -m kvstore.shard
```

```sh
# Terminal 3: start shard-2 on port 8082; it also registers with the Coordinator.
SHARD_ID=shard-2 PORT=8082 .venv/bin/python -m kvstore.shard
```

Each shard registers itself with the Coordinator at startup. Before two shards have registered, record operations return `503`; table registration still works. To use other addresses, set `COORDINATOR_URL` and `SHARD_ADDRESS` for each shard.

In a fourth terminal, run these requests in order. The expected status is shown in each comment:

```sh
# 1. Check that the Coordinator and both shard processes respond: each returns 200.
curl -i http://127.0.0.1:8080/health
curl -i http://127.0.0.1:8081/health
curl -i http://127.0.0.1:8082/health

# 2. Register the logical users table with the Coordinator: 201 Created.
#    partition_key is metadata; record keys will come from the URL.
curl -i -X POST http://127.0.0.1:8080/tables \
  -H 'Content-Type: application/json' \
  -d '{"table_name":"users","partition_key":"user_id"}'

# 3. Create users/123 through the Coordinator: 201 Created.
#    With shard-1 and shard-2, the hash ring assigns this key to shard-2.
curl -i -X PUT http://127.0.0.1:8080/tables/users/records/123 \
  -H 'Content-Type: application/json' \
  -d '{"value":{"name":"Anna"}}'

# 4. Read the same record directly from shard-2: 200 OK.
#    Reading it directly from shard-1 gives 404: the record was not copied there.
#    These /internal requests are only for local inspection; clients normally use port 8080.
curl -i http://127.0.0.1:8082/internal/records/users/123
curl -i http://127.0.0.1:8081/internal/records/users/123

# 5. Create another record through the Coordinator: 201 Created.
#    The ring assigns users/456 to shard-1, so direct reading there returns 200.
curl -i -X PUT http://127.0.0.1:8080/tables/users/records/456 \
  -H 'Content-Type: application/json' \
  -d '{"value":{"name":"Bohdan"}}'
curl -i http://127.0.0.1:8081/internal/records/users/456

# 6. Read and check existence through the Coordinator.
#    GET returns 200 with JSON; HEAD returns 200 with headers and no response body.
curl -i http://127.0.0.1:8080/tables/users/records/123
curl -I http://127.0.0.1:8080/tables/users/records/123

# 7. Try to CREATE users/123 again: 409 Conflict; the original value is unchanged.
curl -i -X PUT http://127.0.0.1:8080/tables/users/records/123 \
  -H 'Content-Type: application/json' \
  -d '{"value":{"name":"Changed"}}'
curl -i http://127.0.0.1:8080/tables/users/records/123

# 8. Delete users/456: 204 No Content. Repeating DELETE also returns 204.
#    HEAD then returns 404 because that record is gone.
curl -i -X DELETE http://127.0.0.1:8080/tables/users/records/456
curl -i -X DELETE http://127.0.0.1:8080/tables/users/records/456
curl -I http://127.0.0.1:8080/tables/users/records/456

# 9. Try to register a new shard after records were created: 409 Conflict.
#    Membership stays locked even though users/456 was deleted.
curl -i -X POST http://127.0.0.1:8080/internal/shards/register \
  -H 'Content-Type: application/json' \
  -d '{"shard_id":"shard-3","address":"http://127.0.0.1:8083"}'
```

Optional failure check: stop **shard-2** in terminal 3 with `Ctrl+C`, then run the request below. The Coordinator returns `503 Service Unavailable` for `users/123`; it does not look for that record on shard-1. Because shard storage is in memory, stopping shard-2 also discards its data.

```sh
# 10. Verify that an unavailable owner yields 503 rather than rerouting the read.
curl -i http://127.0.0.1:8080/tables/users/records/123
```

The shard record API is under `/internal/records/{table_name}/{key}` and is intended for Coordinator traffic.

You may add another shard only before the first successful CREATE. After a confirmed write, or a CREATE whose result is uncertain due to a shard failure, changes to shard membership return `409`; registering the same ID and address again remains allowed. Restart the complete in-memory deployment empty rather than attaching a new Coordinator ring to shards that may still hold records.

## Milestone 1 artifacts

- Network CloudFormation template: `infra/network/network.yaml`
- IAM policy and role templates: `infra/iam/`
- Reproducibility evidence: `network-evidence.md`
- Quota and budget assessments: `quotas-review.md`, `cost_estimation.md`
- AI architecture critique: `ai-design-review.md`
