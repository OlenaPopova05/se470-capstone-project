# Kafka Deployment and Durability

**Status:** Accepted

## Context

Kafka transports shard mutation events and retains them for follower and leader replay. Application replicas and Kafka broker replicas are distinct: Kafka storage does not count toward the application's N = 3 or W = 1. The educational deployment must balance replay capability, broker availability, sandbox quotas, and cost.

## Alternatives Considered

### Follower consumption

- **Shared consumer group:** Kafka would distribute a shard's single partition to one follower, leaving the other without a complete copy.
- **Independent groups:** Each follower receives the full shard stream and can recover at its own pace.

### Log retention

- **Time or size limit:** Bounds disk usage but can remove events needed to reconstruct old records.
- **Log compaction:** Could retain current keyed state but changes full-history and tombstone recovery semantics.
- **Unlimited retention without compaction:** Preserves the complete mutation history for replay but grows without bound.

### Broker layout and producer acknowledgement

- **One broker:** Simple and cheaper, but a shared single point of failure with only one Kafka copy.
- **Three brokers:** Can replicate the log and tolerate broker failure but require more storage, networking, KRaft coordination, and cost.
- **Producer acks=0 or acks=1:** Reduce acknowledgement requirements but do not provide the chosen explicit strongest available publication acknowledgement.
- **Producer acks=all:** Fits Kafka-first publication and producer idempotency; in a one-broker cluster it still acknowledges only that one broker.

## Decision

Each follower uses a **stable, independent consumer group** associated with its logical shard and replica identity. Both consume the complete shard topic and process its one partition sequentially. The leader's reconciliation progress is independent of follower group offsets.

Replication topics retain the full log without compaction or automatic time and size expiration:

~~~properties
cleanup.policy=delete
retention.ms=-1
retention.bytes=-1
~~~

Milestone 3 uses **one persistent Kafka broker** in single-node KRaft mode, shared by all logical shards. Topic replication factor and min.insync.replicas are both **1**. Kafka configuration is managed through IaC. A future three-broker design may use topic replication factor 3, min.insync.replicas 2, independent storage, and an appropriate KRaft controller quorum; it is not part of M3.

The leader producer uses **acks=all** and **enable.idempotence=true**, with **retries > 0** and **max.in.flight.requests.per.connection <= 5** or equivalent compatible client settings. Automatic producer retries should not duplicate a record within the supported producer session. Internal application retries preserve the original event ID, version, and payload. Application-level version checks remain necessary for replay, application retries, and producer restarts. Producer idempotency does not make client requests exactly-once.

With one broker and topic replication factor 1, **acks=all confirms only the single Kafka replica's acceptance**. It is a prerequisite to the application's Kafka-first write success, not an application replica acknowledgement or an additional W vote. It does not by itself mean the message was synchronously flushed to physical disk. The leader's separate durable SQLite application is required for W = 1.

This layout is chosen to demonstrate application-level replication and recovery at manageable cost. Broker memory, storage, network access, IaC permissions, and actual workload throughput must be validated in AWS Academy before deploying M3.

## Consequences

- A follower can be down without stopping another follower's consumption. Both consume each event, increasing Kafka read traffic.
- Complete retained history supports full replay without a snapshot, while disk usage and replay time grow indefinitely. Disk exhaustion can stop publication.
- Unlimited retention does not protect against broker disk loss, topic deletion, or destruction of the Kafka host. One broker is a shared single point of failure; permanent loss may make full recovery impossible.
- Kafka unavailability prevents successful new writes and stops replay. Already ready application replicas may still serve reads if the requested read quorum responds.
- Replacing the whole deployment does not preserve data unless required Kafka and replica storage survive. The sandbox storage and cost limits must be monitored.
- Multi-broker availability, snapshots, archival, and log truncation are deferred.

## References

- [Apache Kafka topic retention configuration](https://kafka.apache.org/43/configuration/topic-configs/)
- [Apache Kafka producer acknowledgements and idempotency](https://kafka.apache.org/43/configuration/producer-configs/)
- [Apache Kafka consumer groups and offsets](https://kafka.apache.org/43/javadoc/org/apache/kafka/clients/consumer/KafkaConsumer.html)
