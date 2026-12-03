#!/usr/bin/env bash
set -euo pipefail

# The stable refresh wrapper runs this script from the newly downloaded archive
# on every boot, including CloudFormation updates of existing instances.
printf 'M3 setup started for %s at %s\n' "$MODE" "$(date -u)" >/dev/console || true
install -m 0644 /opt/kvstore/infra/application/m3-diagnostics.service \
  /etc/systemd/system/kvstore-m3-diagnostics.service
install -m 0644 /opt/kvstore/infra/application/m3-diagnostics.timer \
  /etc/systemd/system/kvstore-m3-diagnostics.timer
systemctl daemon-reload
systemctl enable --now kvstore-m3-diagnostics.timer
diagnostic_role="$MODE"
if [[ "$MODE" == replica ]]; then
  diagnostic_role="replica-$REPLICA_HOST"
fi
if ! printf 'M3 setup reached diagnostic initialization at %s\n' "$(date -u)" | \
    aws --region "$AWS_DEFAULT_REGION" s3 cp - \
      "s3://$ARTIFACT_BUCKET/diagnostics/latest-$diagnostic_role-boot.txt" \
      --sse AES256 --only-show-errors; then
  echo "Could not upload M3 boot marker for $diagnostic_role" >&2
fi

install -m 0644 /opt/kvstore/infra/application/m3-refresh.service /etc/systemd/system/kvstore-m3-refresh.service

if [[ "$MODE" == broker ]]; then
  /bin/bash /opt/kvstore/infra/application/m3-broker-setup.sh
  install -m 0644 /opt/kvstore/infra/application/m3-kafka.service /etc/systemd/system/kvstore-m3-kafka.service
  install -m 0644 /opt/kvstore/infra/application/m3-topics.service /etc/systemd/system/kvstore-m3-topics.service
  systemctl daemon-reload
  systemctl enable kvstore-m3-kafka.service kvstore-m3-topics.service
  # The start jobs wait until this refresh service has finished.
  systemctl --no-block restart kvstore-m3-kafka.service
  systemctl --no-block restart kvstore-m3-topics.service
  exit 0
fi

aws s3 cp "s3://$ARTIFACT_BUCKET/$REPAIR_TOKEN_KEY" /etc/kvstore-m3-token
chmod 0600 /etc/kvstore-m3-token
REPAIR_SHARED_TOKEN=$(cat /etc/kvstore-m3-token)
if [[ ! "$REPAIR_SHARED_TOKEN" =~ ^[0-9a-f]{64}$ ]]; then
  echo 'Downloaded repair token has an invalid format' >&2
  exit 1
fi

dnf install -y python3.11 python3.11-pip
python3.11 -m venv /opt/kvstore/.venv
/opt/kvstore/.venv/bin/python -m pip install --no-index \
  --find-links /opt/kvstore/wheels -r /opt/kvstore/requirements.txt

if ! id -u kvstore >/dev/null 2>&1; then
  useradd --system --home-dir /var/lib/kvstore --shell /sbin/nologin kvstore
fi
install -d -o kvstore -g kvstore -m 0750 /var/lib/kvstore
install -d -o root -g kvstore -m 0750 /etc/kvstore-m3

if [[ "$MODE" == coordinator ]]; then
  install -d -o kvstore -g kvstore -m 0750 /var/lib/kvstore/coordinator
  cat > /etc/kvstore-m3/coordinator.env <<ENV
HOST=0.0.0.0
PORT=8080
STORAGE_MODE=replicated
COORDINATOR_DB_PATH=/var/lib/kvstore/coordinator/catalog.sqlite
REPLICA_TOPOLOGY_FILE=/opt/kvstore/config/m3-topology.example.json
READ_QUORUM=$READ_QUORUM
REPAIR_QUEUE_CAPACITY=128
REPAIR_SHARED_TOKEN=$REPAIR_SHARED_TOKEN
ENV
  chown root:kvstore /etc/kvstore-m3/coordinator.env
  chmod 0640 /etc/kvstore-m3/coordinator.env
  install -m 0644 /opt/kvstore/infra/application/m3-coordinator.service /etc/systemd/system/kvstore-m3-coordinator.service
  systemctl daemon-reload
  systemctl enable kvstore-m3-coordinator.service
  systemctl --no-block restart kvstore-m3-coordinator.service
elif [[ "$MODE" == replica ]]; then
  token=$(curl -fsS -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' \
    http://169.254.169.254/latest/api/token)
  private_ip=$(curl -fsS -H "X-aws-ec2-metadata-token: $token" \
    http://169.254.169.254/latest/meta-data/local-ipv4)
  case "$REPLICA_HOST" in
    A) replica_one=shard-1-leader; replica_two=shard-2-follower-1 ;;
    B) replica_one=shard-1-follower-1; replica_two=shard-2-leader ;;
    C) replica_one=shard-1-follower-2; replica_two=shard-2-follower-2 ;;
    *) echo "Invalid replica host: $REPLICA_HOST" >&2; exit 2 ;;
  esac
  for shard in shard-1 shard-2; do
    if [[ "$shard" == shard-1 ]]; then
      replica_id=$replica_one
      port=8081
    else
      replica_id=$replica_two
      port=8082
    fi
    if [[ "$replica_id" == *-leader ]]; then
      replica_role=leader
    else
      replica_role=follower
    fi
    install -d -o kvstore -g kvstore -m 0750 "/var/lib/kvstore/replicas/$replica_id"
    cat > "/etc/kvstore-m3/$shard.env" <<ENV
HOST=0.0.0.0
PORT=$port
SHARD_ID=$shard
REPLICA_ID=$replica_id
REPLICA_ROLE=$replica_role
REPLICA_DB_PATH=/var/lib/kvstore/replicas/$replica_id/state.sqlite
REPLICA_ADDRESS=http://$private_ip:$port
COORDINATOR_URL=$COORDINATOR_URL
KAFKA_BOOTSTRAP_SERVERS=$KAFKA_BOOTSTRAP_SERVERS
REPAIR_SHARED_TOKEN=$REPAIR_SHARED_TOKEN
ENV
    chown root:kvstore "/etc/kvstore-m3/$shard.env"
    chmod 0640 "/etc/kvstore-m3/$shard.env"
  done
  install -m 0644 /opt/kvstore/infra/application/m3-replica@.service \
    /etc/systemd/system/kvstore-m3-replica@.service
  systemctl daemon-reload
  systemctl enable kvstore-m3-replica@shard-1.service kvstore-m3-replica@shard-2.service
  systemctl --no-block restart kvstore-m3-replica@shard-1.service
  systemctl --no-block restart kvstore-m3-replica@shard-2.service
else
  echo "Invalid M3 service role: $MODE" >&2
  exit 2
fi
