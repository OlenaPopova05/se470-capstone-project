#!/usr/bin/env bash
set -euo pipefail

# This script runs as root from m3-refresh.sh after the app archive is unpacked.
dnf install -y java-17-amazon-corretto-headless
if ! id -u kafka >/dev/null 2>&1; then
  useradd --system --home-dir /var/lib/kafka --shell /sbin/nologin kafka
fi
install -d -o kafka -g kafka -m 0750 /var/lib/kafka /var/lib/kafka/data
install -d -m 0755 /opt/kafka /etc/kafka

if [[ ! -x /opt/kafka/bin/kafka-server-start.sh ]]; then
  aws s3 cp "s3://$ARTIFACT_BUCKET/$KAFKA_ARTIFACT_KEY" /tmp/kafka-m3.tgz
  echo 'c2063485f90312bba795052df3e49b8eea337adf97f1111b946c60771c7a2f088055d2ccc7221d72fe30bd6a3f7a58348f14e14240eaddfe60446ea1c033618b  /tmp/kafka-m3.tgz' | sha512sum --check -
  tar -xzf /tmp/kafka-m3.tgz -C /opt/kafka --strip-components=1 --no-same-owner
fi
# Kafka's launcher writes GC and application logs here before the broker starts.
install -d -o kafka -g kafka -m 0750 /opt/kafka/logs

token=$(curl -fsS -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' \
  http://169.254.169.254/latest/api/token)
private_ip=$(curl -fsS -H "X-aws-ec2-metadata-token: $token" \
  http://169.254.169.254/latest/meta-data/local-ipv4)
cat > /etc/kafka/server.properties <<ENV
process.roles=broker,controller
node.id=1
controller.quorum.bootstrap.servers=127.0.0.1:9093
controller.listener.names=CONTROLLER
listeners=PLAINTEXT://0.0.0.0:9092,CONTROLLER://127.0.0.1:9093
advertised.listeners=PLAINTEXT://$private_ip:9092
listener.security.protocol.map=PLAINTEXT:PLAINTEXT,CONTROLLER:PLAINTEXT
inter.broker.listener.name=PLAINTEXT
log.dirs=/var/lib/kafka/data
num.partitions=1
default.replication.factor=1
min.insync.replicas=1
offsets.topic.replication.factor=1
transaction.state.log.replication.factor=1
transaction.state.log.min.isr=1
auto.create.topics.enable=false
log.cleanup.policy=delete
log.retention.ms=-1
log.retention.bytes=-1
group.initial.rebalance.delay.ms=0
ENV
chmod 0644 /etc/kafka/server.properties

if [[ ! -f /var/lib/kafka/data/meta.properties ]]; then
  if [[ -n "$(find /var/lib/kafka/data -mindepth 1 -print -quit)" ]]; then
    echo 'Kafka data exists without meta.properties; refusing to reformat' >&2
    exit 1
  fi
  cluster_id=$(KAFKA_HEAP_OPTS='-Xms128m -Xmx256m' /opt/kafka/bin/kafka-storage.sh random-uuid)
  runuser -u kafka -- env KAFKA_HEAP_OPTS='-Xms128m -Xmx256m' /opt/kafka/bin/kafka-storage.sh format \
    --standalone --cluster-id "$cluster_id" --config /etc/kafka/server.properties
fi
