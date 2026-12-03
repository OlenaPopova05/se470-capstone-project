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
# Session Manager is unavailable in the private subnets. Capture service state
# on the EC2 serial console and in the private S3 artifact bucket after startup.
if ! systemd-run --unit="kvstore-m3-diagnostics-$MODE-$(date +%s)" \
    --on-active=180s /bin/bash /opt/kvstore/infra/application/m3-diagnostics.sh; then
  echo 'Could not schedule M3 serial-console diagnostics' >&2
fi
exec /bin/bash /opt/kvstore/infra/application/m3-setup.sh
