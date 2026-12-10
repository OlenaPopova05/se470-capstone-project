# Online Shard Rebalancing

**Status:** Accepted

## Context

The [M2 ring](../../../kvstore/ring.py) hashes length-prefixed table/key pairs with SHA-256 and assigns 100 virtual nodes per shard. The [M3 Coordinator](../../../kvstore/coordinator.py) routes through a configured replica topology. Registration refreshes known endpoints. The [M3 state decision](../milestone-3/coordinator-state-management.md) deliberately keeps ownership stable across replica failures. M5 introduces planned membership changes after records exist.

## Alternatives Considered

| Option | Trade-off |
| --- | --- |
| Stop traffic and redistribute all records | Easy to verify offline. It interrupts reads and processes keys whose owners did not change. |
| Switch immediately, fall back on read misses and write to both leaders | Routes traffic to the new shard early. A miss can mask a deletion, two leaders can allocate the same next version, and a partial dual write makes CREATE outcomes ambiguous. |
| Copy affected state, replay changes, then switch ownership | Keeps the source authoritative during copying. Requires a durable handoff and a brief wait for affected writes at cutover. |

## Decision

Keep the M2 ring and M3 replica set per shard. Save the active ring generation and at most one proposed membership change beside the Coordinator's SQLite table catalog. Derive both rings from stable shard IDs. Use the configured identity and private-peer checks for registration. A heartbeat or node failure alone cannot change membership.

Scan consistent leader SQLite snapshots in batches. Transfer only records whose owners differ between the two rings, including permanent tombstones. Capture the source's next Kafka offset in the same snapshot. After copying, replay affected changes from that offset. Import into the destination leader's journal with the original per-key version, UTC timestamp, UUID and active/deleted state. Followers consume their own topic at its own offsets. Preserve the [M4 LWW and integrity rules](../milestone-4/last-write-wins.md). Ordinary CREATE allocates a new version, and follower repair bypasses Kafka. Neither is a suitable import path.

Keep serving reads, existence checks and mutations on the source until handoff. Briefly queue new mutations for moving keys, finish in-flight writes and reconcile uncertain publications. Catch up to a fixed source boundary and verify the imported state on all three destination replicas before committing the new generation. Release queued writes through the committed ring. Apply the same protocol to remove shard 3. Save progress so a Coordinator restart can safely repeat work and recover the committed owner.

## Consequences

With the current IDs, moving from two shards to three transfers about 32.65% of the hash space. Actual key counts and Zipfian traffic shares must be measured separately. Only affected writes should wait at cutover. Measure that delay under load. After handoff, retire source copies with replay-safe internal cleanup. A public DELETE would create a new user-visible tombstone. Once the destination has accepted new writes, returning ownership requires another handoff. See the [change design](../../../openspec/scale-replicated-store/design.md).
