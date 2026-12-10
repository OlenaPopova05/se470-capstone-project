#!/usr/bin/env bash
set -euo pipefail
export KAFKA_HEAP_OPTS='-Xms128m -Xmx256m'

for attempt in $(seq 1 60); do
  if /opt/kafka/bin/kafka-broker-api-versions.sh \
      --bootstrap-server 127.0.0.1:9092 >/dev/null 2>&1; then
    break
  fi
  if [[ "$attempt" -eq 60 ]]; then
    echo 'Kafka broker did not become ready' >&2
    exit 1
  fi
  sleep 2
done

shards=(shard-1 shard-2)
if [[ "${ENABLE_M5:-false}" == true ]]; then
  shards+=(shard-3)
fi
for shard in "${shards[@]}"; do
  /opt/kafka/bin/kafka-topics.sh --bootstrap-server 127.0.0.1:9092 \
    --create --if-not-exists --topic "$shard.events" --partitions 1 \
    --replication-factor 1 --config min.insync.replicas=1 \
    --config cleanup.policy=delete --config retention.ms=-1 \
    --config retention.bytes=-1
  description=$(/opt/kafka/bin/kafka-topics.sh --bootstrap-server 127.0.0.1:9092 \
    --describe --topic "$shard.events")
  [[ "$description" == *"PartitionCount: 1"* && "$description" == *"ReplicationFactor: 1"* \
     && "$description" == *"min.insync.replicas=1"* \
     && "$description" == *"cleanup.policy=delete"* \
     && "$description" == *"retention.ms=-1"* \
     && "$description" == *"retention.bytes=-1"* ]] || {
    echo "Unexpected Kafka topology for $shard.events: $description" >&2
    exit 1
  }
  echo "$description"
done
