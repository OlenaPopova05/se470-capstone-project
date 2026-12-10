#!/usr/bin/env bash
set -euo pipefail

compose_file="${1:-docker-compose.m3.yml}"
if [[ $# -gt 0 ]]; then
  shift
fi
if [[ $# -eq 0 ]]; then
  set -- shard-1 shard-2
fi
for attempt in $(seq 1 30); do
  if docker compose -f "$compose_file" exec -T broker /opt/kafka/bin/kafka-broker-api-versions.sh --bootstrap-server localhost:9092 >/dev/null 2>&1; then
    break
  fi
  if [ "$attempt" -eq 30 ]; then
    echo "Kafka did not become ready" >&2
    exit 1
  fi
  sleep 2
done

for shard in "$@"; do
  docker compose -f "$compose_file" exec -T broker /opt/kafka/bin/kafka-topics.sh \
    --bootstrap-server localhost:9092 --create --if-not-exists \
    --topic "${shard}.events" --partitions 1 --replication-factor 1 \
    --config min.insync.replicas=1 --config cleanup.policy=delete \
    --config retention.ms=-1 --config retention.bytes=-1
  docker compose -f "$compose_file" exec -T broker /opt/kafka/bin/kafka-topics.sh \
    --bootstrap-server localhost:9092 --describe --topic "${shard}.events"
done
