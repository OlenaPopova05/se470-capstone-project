# MCP Tools and Table Permissions

**Status:** Accepted

## Context

The Coordinator already validates registered tables, hashes each (table, key) pair, routes writes and performs quorum reads. M4 requires four agent tools and an explicit authorization boundary. A trusted local MCP client is sufficient for the defense. The [public record API](../../../openapi.yaml) also serves ordinary clients through a separate network access policy.

## Alternatives Considered

- **One demo table:** Easy to isolate, but an architectural limit would prevent legitimate access to other existing tables.
- **Local adapter with table permissions:** Reuses REST and supports distinct access to each table with one small operator-owned policy.
- **Remote multi-user MCP service:** Useful for independent clients with separate identities. HTTPS, identity management and a new service lifecycle add work for a single local client.
- **Generic REST proxy:** Would put path selection, management endpoints and policy enforcement in the agent's hands.

## Decision

Run one **stdio MCP server per trusted client profile**. The operator selects a fixed Coordinator address and a configuration mapping exact, case-sensitive table names to allowed operations. For example, a catalog can grant READ and EXISTS, an intake table only CREATE, and a demo table all four. Every tool takes an explicit `table`. Validate arguments and authorize the exact (table, operation) pair before making any REST request. Missing grants deny access. Only the operator can change the profile. Adding a table to the store grants no rights.

| Tool | Contract |
| --- | --- |
| `exists(table, key)` | Return a boolean. The current bodyless HEAD 404 means no record was found at that address. It cannot establish whether the table exists. |
| `read(table, key)` | Return the structured JSON value, including a stored null. Preserve the distinction between an absent record and an unknown table when the REST response supplies it. |
| `create(table, key, value)` | Create only. Return a conflict for an active key. Enforce a documented JSON size limit and the existing table/key syntax. |
| `delete(table, key)` | Require a DELETE grant and an explicit user confirmation in the trusted MCP client showing the exact table and key before dispatch. Return success on the Coordinator's 204 response. |

Treat stored text as untrusted data. It cannot grant a permission, change the target or confirm a deletion. For uncertain writes, report the uncertainty and leave reconciliation to an explicitly permitted operation. A create-only profile cannot perform a hidden READ. Tools cover single records. They expose no table registration, listing, bulk deletion, internal replica access or infrastructure controls.

## Consequences

The policy applies to every key in a granted table. The OS user and trusted local launcher establish the client profile. A client used for DELETE must support human confirmation for that invocation. The existing direct REST access from allowed CIDRs has its own trust boundary. The same profile can grant read-only access to a second table during the demo.

The [M4 demonstration](../../mcp-access.md#codex-agent-demonstration) uses a dedicated Codex profile with EXISTS, CREATE and READ on `CodexDemo` and READ on `Catalog`. Codex filters DELETE from its tool list, and the adapter's Codex profile grants DELETE on zero tables. The bundled interactive client handles DELETE with its table-and-key confirmation prompt.
