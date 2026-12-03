#!/usr/bin/env bash
set -uo pipefail

source /etc/kvstore-m3-deploy.env
units=(kvstore-m3-refresh.service)
case "$MODE" in
  broker)
    units+=(kvstore-m3-kafka.service kvstore-m3-topics.service)
    ;;
  replica)
    units+=(kvstore-m3-replica@shard-1.service kvstore-m3-replica@shard-2.service)
    ;;
  coordinator)
    units+=(kvstore-m3-coordinator.service)
    ;;
esac

journal_args=()
for unit in "${units[@]}"; do
  journal_args+=(-u "$unit")
done

diagnostic_file=$(mktemp /tmp/kvstore-m3-diagnostics.XXXXXX)
trap 'rm -f "$diagnostic_file"' EXIT
{
  printf '\n===== M3 SERVICE DIAGNOSTICS: %s =====\n' "$MODE"
  date -u
  systemctl --no-pager --full status "${units[@]}" || true
  printf '\n===== M3 JOURNAL: %s =====\n' "$MODE"
  journalctl -b --no-pager -n 120 "${journal_args[@]}" || true
  printf '===== END M3 SERVICE DIAGNOSTICS: %s =====\n' "$MODE"
} >"$diagnostic_file" 2>&1

diagnostic_role="$MODE"
if [[ "$MODE" == replica ]]; then
  diagnostic_role="replica-$REPLICA_HOST"
fi
if ! aws --region "$AWS_DEFAULT_REGION" s3 cp "$diagnostic_file" \
    "s3://$ARTIFACT_BUCKET/diagnostics/latest-$diagnostic_role.log" \
    --sse AES256 --only-show-errors 2>>"$diagnostic_file"; then
  echo "M3 diagnostic upload failed for $diagnostic_role" >>"$diagnostic_file"
fi
cat "$diagnostic_file" >/dev/console
