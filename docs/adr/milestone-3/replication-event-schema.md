# Replication Event Schema and Scope

**Status:** Accepted

## Context

A replica must reconstruct record state from Kafka without consulting the client's original request. Events therefore need a complete value or deletion marker, a record identity, ordering metadata, and a format version. The shard log should contain record mutations rather than Coordinator control-plane activity.

## Alternatives Considered

### Event payload

- **Operation-based delta:** Can be small, but replay depends on previous state and duplicate application may change the result.
- **Full resulting state:** Can be larger, but is straightforward to apply idempotently and compare by version.

### Serialization

- **JSON:** Human-readable and compatible with the current REST application; requires explicit validation and uses more bytes.
- **Protocol Buffers or Avro:** More compact or schema-oriented, but require additional tooling and schema management for this project.

### Log scope

- **All operations:** Would mix reads, table definitions, membership, and record changes in one replication stream.
- **Record mutations only:** Keeps shard replicas focused on their record state, but requires a separate way to recover Coordinator metadata.

## Decision

Use **JSON full-state mutation events** with an explicit integer **schema_version**. A PUT event carries the complete resulting JSON value. A DELETE event carries a versioned deletion marker. The operation field, not a null value, distinguishes deletion: a PUT may legitimately store JSON null.

The initial event fields are:

| Field | Type | Meaning |
| --- | --- | --- |
| schema_version | Integer | Event format version, independent of record version |
| event_id | UUID string | Identity of one logical mutation |
| shard_id | String | Owning logical shard |
| operation | PUT or DELETE | Mutation type |
| table_name | String | Logical table |
| key | String | Record key |
| value | JSON value or null | Complete PUT value; null for DELETE |
| version | Integer | Per-record version |
| timestamp | UTC timestamp | Diagnostics and lag observation |

For example, a record mutation can be represented as:

~~~json
{
  "schema_version": 1,
  "event_id": "550e8400-e29b-41d4-a716-446655440000",
  "shard_id": "shard-1",
  "operation": "PUT",
  "table_name": "users",
  "key": "Alice",
  "value": 200,
  "version": 2,
  "timestamp": "2026-11-29T15:30:00Z"
}
~~~

An internal retry of the same mutation keeps its event ID, version, and payload. The record version compares states of **the same (table_name, key)** only. Kafka's partition offset identifies a log position for checkpoint and replay; it is not a field in this JSON payload or the record version. The timestamp is for diagnostics, not ordering or conflict resolution.

A DELETE uses the same schema with **operation = DELETE**, **value = null**, and a newer version. It remains a normal non-null Kafka JSON message, so replay retains the deletion information.

Shard topics contain **PUT for CREATE or an accepted value replacement, and DELETE for deletion**. The M2 external PUT remains create-only until a separately specified API change; the event operation name does not itself add overwrite behavior. READ and EXISTS do not publish events. Table registration, shard and replica membership, routing configuration, and other Coordinator metadata are excluded. Shard replicas do not need an independent table catalog in the current request path; Coordinator state needs its own persistence and recovery decision.

Full-state JSON events fit the existing key-value model and make replay and defense demonstrations easy to inspect.

## Consequences

- Events contain the information needed for version-based replica application and recovery.
- Schema evolution requires validation and compatibility rules for schema_version.
- Full values and event metadata increase Kafka storage use.
- Replaying shard mutation logs alone cannot restore the Coordinator's table catalog or routing state.
- [Versioning and idempotency](record-versioning-and-idempotency.md) and [tombstone handling](deletion-and-tombstone-strategy.md) define how the fields are applied.
