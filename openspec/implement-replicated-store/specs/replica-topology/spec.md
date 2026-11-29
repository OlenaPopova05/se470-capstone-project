## ADDED Requirements

### Requirement: Stable logical shard ownership

The Coordinator SHALL load a static M3 topology with one configured leader and two configured followers per logical shard. It SHALL construct the same SHA-256 ring with 100 virtual nodes per logical shard and the same length-prefixed `(table_name, key)` encoding used in M2. Replica addresses, readiness, and temporary failures SHALL NOT change ring positions or route a key to a different logical shard. Writes SHALL be routed only to the owning shard's configured leader.

#### Scenario: One replica becomes unavailable
- **WHEN** a replica fails a readiness check
- **THEN** the key's logical owner remains unchanged and only that replica's eligibility changes.

#### Scenario: Leader unavailable
- **WHEN** the owning shard's leader is not ready
- **THEN** the Coordinator returns `503` and does not route the write to a follower or another shard.

### Requirement: Replica registration and readiness

Each replica SHALL register its configured shard ID, replica ID, role, and current endpoint at startup and periodically. The Coordinator SHALL validate these fields against the static topology, accept an idempotent refresh, and reject unknown or conflicting identities. Because registration shares the public API port, the Coordinator SHALL reject direct peer addresses outside the configured private replica network, require the announced endpoint host to equal the direct peer IP and its port to match the configured replica port, and SHALL NOT trust `X-Forwarded-For` for this check. Registration SHALL NOT imply that a replica is ready. Recovering or unavailable replicas SHALL be excluded from normal read targets; the requested quorum SHALL never be reduced to compensate.

#### Scenario: Coordinator restarts while replicas keep running
- **WHEN** the Coordinator reloads its topology and catalog
- **THEN** periodic replica registrations repopulate current endpoints without changing record ownership or requiring replica restarts.

#### Scenario: Recovering replica registers
- **WHEN** a replica announces its endpoint before completing replay
- **THEN** it remains ineligible for normal reads until it reports and passes readiness.

#### Scenario: Public client attempts replica registration
- **WHEN** a caller outside the configured private replica network sends a registration request to the Coordinator's public port
- **THEN** the Coordinator rejects it with `403` even if the caller supplies a configured replica ID.

### Requirement: Persistent Coordinator table catalog

The Coordinator SHALL commit table definitions to local SQLite before returning successful registration and SHALL reload them before serving table-dependent requests after an ordinary process restart. It SHALL preserve the existing uniqueness and validation rules. An unreadable or corrupt expected catalog SHALL make initialization fail explicitly rather than appear as an empty catalog. Kafka shard mutation topics SHALL NOT be used to reconstruct table definitions.

#### Scenario: Coordinator process restart
- **WHEN** a registered table's Coordinator process restarts with its SQLite database intact
- **THEN** the table remains registered and can be used after startup.

#### Scenario: Catalog corruption
- **WHEN** an expected Coordinator database cannot be validated
- **THEN** the Coordinator does not acknowledge new table registrations or route records as though it had an empty catalog.
