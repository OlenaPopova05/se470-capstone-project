# Asynchronous Replica Synchronization with Apache Kafka

**Status:** Accepted

## Context

Milestone 3 needs an ordered mutation history that followers can consume independently and replay after a temporary failure. The chosen [replication configuration](replication-strategy.md) has one leader, two followers, N = 3, W = 1, and a default strict read quorum of R = 3.

We need to decide how mutations are delivered, when a write succeeds, what replicas may expose to reads, and how they recover missed events. This decision must not introduce follower acknowledgements into the synchronous write path.

## Alternatives Considered

### 1. Direct HTTP replication

The leader sends mutations to each follower over HTTP. This fits the existing REST services but requires us to implement event retention, retries, missed-range detection, and replay.

### 2. Message queue replication

A broker such as RabbitMQ delivers mutation messages. It supports asynchronous delivery, but retaining and replaying the complete ordered mutation history would require additional design.

### 3. File-based replication log

The leader appends events to a file or object storage. This avoids a Kafka broker but requires custom event discovery, ordering, polling, offset tracking, and follower replay.

### 4. Apache Kafka

The leader publishes mutations to a retained Kafka log. Followers can consume independently and replay from their own positions. Kafka adds an infrastructure dependency and requires a retention policy that covers recovery.

## Decision

Use **Apache Kafka as the append-only replication log**. The leader of each logical shard produces its mutation events. Each follower uses a distinct consumer group so both followers receive the complete event stream for their shard rather than sharing its events. [Log Structure and Ordering Guarantees](log-structure-and-ordering-guarantees.md) defines the topics and order; [Record Versioning and Idempotency](record-versioning-and-idempotency.md) defines version assignment.

### Write order and acknowledgement

Use a **Kafka-first** write order:

1. The Coordinator routes the write to the owning shard's leader.
2. The leader validates the operation and assigns a new record version.
3. The leader publishes the mutation event to Kafka and receives confirmation of publication.
4. The leader durably applies the mutation to its own local record store.
5. The leader returns success to the client.

Both successful Kafka publication and durable leader persistence are required for success. The Kafka broker's acknowledgement is a publication prerequisite, **not** a second application replica acknowledgement. The leader's durable copy alone satisfies W = 1. The leader does not wait for either follower and does not accept application-level HTTP acknowledgements from them.

Kafka-first ordering records an event before the leader changes its local state. If the leader stops after publication but before local application, it can reconstruct the missing state from the log before accepting new writes or assigning further versions. If publication has an uncertain outcome, the leader must reconcile with Kafka before reusing a version or continuing a conflicting write. No transactional outbox is required for this publication order.

### Visibility and read behavior

Each replica exposes a mutation immediately after applying it to its local record store. A follower can consume a published event before the leader finishes its own local write and can therefore briefly hold a newer version than the leader. The Coordinator selects the highest valid version among the responses required by the chosen read mode, regardless of replica role.

A read may consequently observe a mutation before its write request receives success. There are no separate COMMIT events, pending versions, or distributed commit protocol. The system does not guarantee committed-only reads or linearizability.

### Delivery and recovery

Process events with **at-least-once semantics**. Replayed or redelivered events must be applied idempotently, and an older version must not overwrite a newer value or tombstone. Each replica maintains a persistent local checkpoint corresponding to its durably applied record state and advances it only after durable application.

A replica with intact local storage resumes from its checkpoint and replays the missing range. A replica that lost local state can recover only if Kafka still retains all required events. The leader also replays published but unapplied events after a crash. Recovering replicas do not serve normal reads until their initial recovery criteria are met; the leader does not accept writes or assign versions until its own recovery is complete. [Replica Storage and Recovery](replica-storage-and-recovery.md) defines SQLite storage and atomic checkpoint handling.

### Failure handling

If Kafka publication or durable leader persistence cannot be completed before the request deadline, return an explicit error. Do not silently weaken the required write condition. A failed or timed-out request may still have been published or applied; its result is uncertain and the timeout does not imply rollback.

Automatic leader election, synchronous follower acknowledgements, separate acknowledgement topics, and separate commit events are outside this decision.

Kafka was chosen because its retained log supports independent follower consumption and offset-based replay while keeping the follower path asynchronous. The broker's availability and log retention become operational requirements that must be checked in the AWS Academy deployment.

## Consequences

- Follower delays do not add to the synchronous write latency, but successful writes depend on Kafka and durable leader storage.
- Followers may lag behind the leader or briefly be ahead of its local state.
- A read can expose a published mutation whose client write has not succeeded; R = 3 does not remove this behavior.
- Duplicate delivery requires idempotent application and version checks.
- Recovery after local data loss depends on Kafka retaining the complete necessary history.
- Kafka adds compute, storage, networking, and operational costs. Its sandbox deployment and budget must be verified before implementation.
- If the leader is unavailable, writes stop until it recovers; automatic failover is not provided.
