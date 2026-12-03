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
exec /bin/bash /opt/kvstore/infra/application/m3-setup.sh
