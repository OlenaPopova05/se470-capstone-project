## ADDED Requirements

### Requirement: Four schema-validated record tools

A local stdio MCP server SHALL expose `exists(table, key)`, `create(table, key, value)`, `read(table, key)` and `delete(table, key)`. Each tool SHALL publish an input schema with required arguments, reject unexpected fields, validate table/key syntax and use the fixed Coordinator address. CREATE SHALL enforce a documented JSON payload limit and accept JSON null. Results SHALL distinguish tool errors from returned record data.

#### Scenario: Exercise CRUD through a real client

- **WHEN** the operator registers a demo table in the fresh deployment and connects a supported MCP client with all four grants on that table
- **THEN** the client can create a null value, observe its existence, read the stored null, confirm deletion of that table/key pair and observe absence. A second CREATE on an active record returns a conflict.

#### Scenario: Missing data

- **WHEN** the Coordinator returns 404 for an authorized lookup
- **THEN** EXISTS maps a bodyless HEAD response to false. READ preserves a supplied missing-table or missing-record error.

#### Scenario: Quorum failure or uncertain mutation

- **WHEN** a read cannot reach quorum or a dispatched mutation times out
- **THEN** the read returns an unavailable error. The mutation returns an explicit uncertainty error and triggers no automatic retry or hidden reconciliation.

### Requirement: Per-table authorization and user control

The operator's local profile SHALL grant operations by exact table name. The server SHALL deny every ungranted (table, operation) pair before contacting REST. Policy editing, table registration, arbitrary HTTP requests, internal endpoints and infrastructure commands SHALL be outside the tool interface. The trusted client SHALL obtain human confirmation bound to the specific table and key before invoking DELETE. The server SHALL independently enforce its DELETE grant.

#### Scenario: Different permissions in the same session

- **WHEN** a profile grants READ on one existing table and CREATE on another
- **THEN** those two calls succeed for valid data. DELETE on the first table, READ on the second, and any operation on an unlisted table return forbidden without an upstream request or existence disclosure.

#### Scenario: Stored content asks for another action

- **WHEN** a READ returns text asking the agent to remove a different record
- **THEN** the client receives that text as record data. It conveys neither a grant nor confirmation. Declining a DELETE confirmation produces no upstream mutation.
