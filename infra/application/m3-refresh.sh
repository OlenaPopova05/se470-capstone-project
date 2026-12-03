#!/usr/bin/env bash
set -euo pipefail

# Keep this wrapper stable across updates; run the setup from the newly
# downloaded archive on every boot.
set -a
source /etc/kvstore-m3-deploy.env
set +a
install -d -m 0755 /opt/kvstore
aws s3 cp "s3://$ARTIFACT_BUCKET/$ARTIFACT_KEY" /tmp/kvstore-m3.tar.gz
tar -xzf /tmp/kvstore-m3.tar.gz -C /opt/kvstore
# Session Manager is unavailable in the private subnets. The timer captures
# service state after this refresh job exits and the application services start.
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
if ! printf 'M3 refresh reached diagnostic setup at %s\n' "$(date -u)" | \
    aws --region "$AWS_DEFAULT_REGION" s3 cp - \
      "s3://$ARTIFACT_BUCKET/diagnostics/latest-$diagnostic_role-boot.txt" \
      --sse AES256 --only-show-errors; then
  echo "Could not upload M3 boot marker for $diagnostic_role" >&2
fi
exec /bin/bash /opt/kvstore/infra/application/m3-setup.sh
