# Coordinator State Management

**Status:** Accepted

## Context

In M2 the Coordinator keeps table definitions, shard addresses, and the hash ring in memory. A Coordinator restart loses the table catalog and address registry even if shard records survive. Shards register only on startup, so running shards may not re-register after an independent Coordinator restart. M3 also needs one leader and two followers per logical shard without changing record ownership during a temporary failure.

## Alternatives Considered

### Table catalog

- **Memory only:** Preserves current code but loses acknowledged registrations on restart.
- **Local SQLite:** Persists the small catalog without a new service and allows the existing dictionary to remain a fast in-memory view; root-volume loss remains a risk.
- **Kafka metadata topic, S3, or DynamoDB:** Could survive Coordinator disk loss or support more Coordinators, but adds replay, network/IAM, concurrency, or service complexity.

### Topology and discovery

- **Dynamic registration or persisted topology:** Supports changes but needs authoritative membership management and must not let a temporary failure remap keys.
- **Static topology from deployment configuration:** Gives stable shard IDs, replica roles, and deterministic ring reconstruction; topology changes require a deployment update.
- **Startup-only or persisted addresses:** Startup-only registration fails after Coordinator restart; persisted addresses can become stale after EC2 replacement.
- **Periodic idempotent registration:** Rebuilds current addresses while leaving logical ownership fixed.

### Ring storage

Persisting every virtual node duplicates configuration. Reconstructing the ring from stable shard IDs and the existing hashing rules avoids another source of truth.

## Decision

Classify Coordinator state as:

- **Persistent application metadata:** Registered table names and partition-key definitions.
- **Deployment configuration:** Logical shard IDs, replica IDs and roles, replication factor, and hashing parameters.
- **Runtime state:** Replica endpoints, registration times, health, and readiness. The ring is derived from deployment configuration.

Use **local SQLite as the table catalog's source of truth**, with the existing self.tables dictionary as an in-memory representation. Keep the current table-registration API and uniqueness rule. Validate and check the definition, commit it to SQLite, update the dictionary, and only then return success. Synchronize concurrent registrations. On startup, validate the schema and reload definitions before table-dependent requests. An unreadable or corrupt expected database causes an initialization failure rather than a silently empty catalog.

Store this SQLite database in a dedicated data directory on the Coordinator's **existing EC2 root volume**; application updates preserve it. Use WAL and synchronous=FULL for durable table registration. M3 does not add a retained EBS volume or a Kafka metadata topic. Root-volume loss may permanently lose the catalog, leaving physical shard records inaccessible until the original definitions are manually restored or re-registered. An empty table cannot be reconstructed from record mutation events. A genuinely fresh deployment may start with an empty catalog.

Use **static logical shard and replica topology** delivered to the running Coordinator through IaC-managed configuration, not merely described in CloudFormation resources. Each shard has one configured leader and two followers. Rebuild the existing SHA-256 consistent hash ring from stable logical shard IDs, the same 100 virtual nodes per shard, and the same record-key encoding. The ring contains logical shards, not individual replicas. Replica availability, addresses, or temporary failures never change ring positions; an unavailable owner yields an error instead of rerouting to another shard.

Extend registration so each replica announces its shard ID, replica ID, configured role, and current endpoint at startup **and periodically**. Re-registration is idempotent and may refresh the endpoint. Validate identity and role against static topology; reject unknown or conflicting registrations. Use a configurable interval and retry policy, and make the Coordinator address discoverable through deployment configuration or a stable endpoint.

Keep the runtime registry in memory. Registration proves an endpoint was announced, not that it is ready. Health and readiness checks distinguish ready, recovering, unavailable, and not-yet-registered replicas; stale endpoints are excluded from eligible targets without changing the ring.

Startup loads and validates topology, opens the SQLite catalog, restores tables, reconstructs the ring, then accepts registrations and evaluates replica readiness. Registration and health endpoints remain usable while routing initializes. Coordinator readiness requires catalog and ring initialization, while an individual operation additionally needs its designated leader or requested read quorum. Routing first chooses the logical shard, then selects its leader for PUT/DELETE or the requested ready replicas for READ/EXISTS. Reads compare versions and tombstones; the Coordinator never silently reduces the requested quorum.

M3 keeps **one active Coordinator**. Shared catalog storage, Coordinator failover, dynamic shard rebalancing, and automatic leader election are deferred. This preserves the existing M2 hashing and validation model while making ordinary Coordinator restarts recoverable.

## Consequences

- Table definitions survive ordinary Coordinator restarts; current replica addresses are rediscovered without restarting the replicas.
- Temporary replica failures do not change record ownership or the hash ring.
- The Coordinator remains a single point of failure, and loss of its root volume has no automatic table-catalog recovery.
- Periodic registration adds small control-plane traffic; static topology requires deployment changes for membership changes.
- [Replica Storage and Recovery](replica-storage-and-recovery.md) governs record data, while [Read Repair](read-repair-strategy.md) operates only after valid replica reads.
