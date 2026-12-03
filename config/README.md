# Milestone 3 topology examples

`m3-topology.example.json` describes the planned AWS layout: three replica hosts, each running one process for `shard-1` on port 8081 and one for `shard-2` on port 8082. `m3-topology.local.example.json` assigns six different ports to run all replicas on one development machine. The logical shard IDs and ring ownership are identical in both files.

Start a replicated Coordinator with `STORAGE_MODE=replicated`, `COORDINATOR_DB_PATH` pointing to its SQLite catalog, and `REPLICA_TOPOLOGY_FILE` pointing to the selected JSON file. A replica process (`python -m kvstore.replica`) requires `SHARD_ID`, `REPLICA_ID`, `REPLICA_ROLE`, and `REPLICA_DB_PATH`; set `PORT`, `REPLICA_ADDRESS`, and `COORDINATOR_URL` to match its topology entry and reachable endpoints. Registrations normally repeat every `REGISTRATION_INTERVAL` seconds (default 10) with ±20% jitter. Consecutive failures increase the base delay to 10, 20, 40, then at most 60 seconds at the default interval; a successful registration resets the delay. Each HTTP attempt has a 3-second timeout.

The current foundation stage deliberately reports replicas as `RECOVERING` and returns `503` for replicated record operations. Kafka catch-up and the leader write path in the next modules will make replicas ready. Milestone 2 `single-node` and `sharded` modes remain available.
