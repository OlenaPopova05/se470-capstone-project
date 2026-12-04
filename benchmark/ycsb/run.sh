#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 || ! "$1" =~ ^https?://[^/]+/?$ ]]; then
  echo 'Usage: bash benchmark/ycsb/run.sh http://COORDINATOR_PUBLIC_IP:8080' >&2
  exit 2
fi
milestone=${MILESTONE:-2}
if [[ "$milestone" != 2 && "$milestone" != 3 ]]; then
  echo 'MILESTONE must be 2 or 3' >&2
  exit 2
fi
for tool in java mvn curl awk tee shasum; do
  command -v "$tool" >/dev/null || { echo "Missing required command: $tool" >&2; exit 2; }
done

script_dir=$(cd "$(dirname "$0")" && pwd)
repo_root=$(cd "$script_dir/../.." && pwd)
cd "$repo_root"
coordinator_url=${1%/}
stamp=$(date -u '+%Y%m%dT%H%M%SZ')
table="ycsb_m${milestone}_${stamp}_$$"
results_dir="$script_dir/results/$stamp-$$"
mkdir -p "$results_dir"

record_count=$(awk -F= '$1 == "recordcount" {print $2}' "$script_dir/workload-m2.properties")
operation_count=$(awk -F= '$1 == "operationcount" {print $2}' "$script_dir/workload-m2.properties")
threads=4

curl -fsS --max-time 5 "$coordinator_url/health" >/dev/null

cat > "$results_dir/environment.txt" <<EOF
UTC run: $stamp
Git revision: $(git -C "$repo_root" rev-parse HEAD)
Milestone: $milestone
Coordinator: $coordinator_url
Region: us-east-1
Shards: 2
EC2 type: ${INSTANCE_TYPE:-not verified; set INSTANCE_TYPE to the deployed application stack parameter}
Client OS: $(uname -srm)
Java: $(java -version 2>&1 | head -n 1)
YCSB core: 0.17.0
Table: $table
Record count: $record_count
Read operation count: $operation_count
Client threads: $threads
Workload source SHA-256: $(shasum -a 256 "$script_dir/workload-m2.properties" | awk '{print $1}')
Binding source SHA-256: $(shasum -a 256 "$script_dir/src/main/java/edu/capstone/ycsb/KvstoreDB.java" | awk '{print $1}')
EOF
if [[ "$milestone" == 3 ]]; then
  cat >> "$results_dir/environment.txt" <<EOF
Replication strategy: single-leader
Replication factor N: 3
Write quorum W: 1
Read quorum R: ${READ_QUORUM:-not verified}
Replica host EC2 type: ${REPLICA_INSTANCE_TYPE:-not verified}
Kafka broker EC2 type: ${BROKER_INSTANCE_TYPE:-not verified}
EOF
fi
cp "$script_dir/workload-m2.properties" "$results_dir/workload-m2.properties"

# Maven resolves YCSB core and packages this repository's REST adapter.
maven_args=()
if [[ -n "${MAVEN_REPO_LOCAL:-}" ]]; then
  maven_args+=("-Dmaven.repo.local=$MAVEN_REPO_LOCAL")
fi
mvn -q -f "$script_dir/pom.xml" "${maven_args[@]}" package \
  org.apache.maven.plugins:maven-dependency-plugin:3.9.0:build-classpath \
  -Dmdep.outputFile="$script_dir/target/classpath.txt"
classpath="$script_dir/target/classes:$(cat "$script_dir/target/classpath.txt")"

status=$(curl -sS --max-time 5 -o "$results_dir/table-response.json" \
  -w '%{http_code}' -X POST "$coordinator_url/tables" \
  -H 'Content-Type: application/json' \
  -d "{\"table_name\":\"$table\",\"partition_key\":\"id\"}")
if [[ "$status" != 201 ]]; then
  echo "Table registration returned HTTP $status; see $results_dir/table-response.json" >&2
  exit 1
fi

echo "Loading $record_count records into $table ..."
java -cp "$classpath" site.ycsb.Client \
  -load -db edu.capstone.ycsb.KvstoreDB \
  -P benchmark/ycsb/workload-m2.properties \
  -p "kvstore.url=$coordinator_url" -p "table=$table" \
  -threads "$threads" 2>&1 | tee "$results_dir/load.txt"

insert_ok=$(awk -F', ' '$1 == "[INSERT]" && $2 == "Return=OK" {print $3}' "$results_dir/load.txt")
if [[ "$insert_ok" != "$record_count" ]]; then
  echo "Expected $record_count successful inserts; got ${insert_ok:-0}. Read $results_dir/load.txt" >&2
  exit 1
fi

echo "Reading $operation_count records from $table ..."
java -cp "$classpath" site.ycsb.Client \
  -t -db edu.capstone.ycsb.KvstoreDB \
  -P benchmark/ycsb/workload-m2.properties \
  -p "kvstore.url=$coordinator_url" -p "table=$table" \
  -threads "$threads" 2>&1 | tee "$results_dir/read.txt"

read_ok=$(awk -F', ' '$1 == "[READ]" && $2 == "Return=OK" {print $3}' "$results_dir/read.txt")
if [[ "$read_ok" != "$operation_count" ]]; then
  echo "Expected $operation_count successful reads; got ${read_ok:-0}. Read $results_dir/read.txt" >&2
  exit 1
fi

echo "Benchmark complete. Commit the raw outputs in $results_dir"
