# Milestone 3 AWS follower outage and recovery

**Run:** 2026-12-04 00:33–00:35 Europe/Kyiv (2026-12-03 22:33–22:35 UTC)  
**Environment:** AWS Academy, `us-east-1`, `capstone-application`, two logical shards, `N=3`, `W=1`, `R=3`  
**Raw evidence:** [JSONL event log](m3-follower-recovery-20261203T223324Z.jsonl)

## Procedure and observations

1. Verified that the stack was `UPDATE_COMPLETE`, all five M3 EC2 instances were running, and the Coordinator returned HTTP 200 for `/health` and `/ready`.
2. Created a fresh table, then wrote and read one distinct record on each logical shard. Both writes returned HTTP 201 and both `R=3` reads returned HTTP 200 with the expected values.
3. Stopped replica host C, which runs `shard-1-follower-2` and `shard-2-follower-2`. Once EC2 reported `stopped`, reads on **both** shards returned HTTP 503 with `Required read quorum is unavailable`. The Coordinator did not lower `R`.
4. While C was stopped, wrote a new record to each shard. Both writes returned HTTP 201, as expected for `W=1` with leaders and Kafka still available.
5. Started C again. After it reached `running`, the `R=3` reads of all four records returned HTTP 200 with their expected values, including the two written during the outage. The last successful read was at 22:35:39 UTC, about 19 seconds after EC2 entered `running`.

## Result and scope

The controlled outage demonstrated strict read quorum failure, continued leader writes, and recovery of quorum reads after the follower host restarted. The writes made while C was stopped were readable after C returned. The implementation makes followers complete startup catch-up to a fixed Kafka end offset before reporting READY, so this end-to-end result is consistent with replay of the missed events. The test did **not** directly inspect follower SQLite checkpoints or Kafka offsets; it therefore does not measure the exact replay range. This was one run, not a latency or reliability benchmark.

Replica host C was restarted at the end of the test, confirmed `running` in EC2, and passed `aws ec2 wait instance-status-ok`. The test table and four records remain in the deployed store until the application stack is deleted.
