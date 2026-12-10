"""Durable membership changes for a single Coordinator."""

import json
import time
from collections import Counter
from contextlib import contextmanager
from threading import Condition, Event, Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from kvstore.observability import log_event
from kvstore.ring import ConsistentHashRing


class RebalanceError(RuntimeError):
    pass


class Rebalancer:
    def __init__(self, catalog, topology, ready_replicas, token):
        self.catalog = catalog
        self.topology = topology
        self.ready_replicas = ready_replicas
        self.token = token
        self.condition = Condition()
        self.writes = Counter()
        self.reads = Counter()
        self.stop = Event()
        self.wake = Event()
        self.worker = None
        self.error = None
        self.state = catalog.routing() or {
            "generation": 0, "active": list(topology.active_shards), "change": None,
        }
        if not set(self.state["active"]) <= topology.shards.keys():
            raise ValueError("Committed shards are missing from the replica inventory")
        self.ring = ConsistentHashRing(self.state["active"])
        change = self.state["change"]
        self.target_ring = ConsistentHashRing(change["target"]) if change else None

    def _save(self, state):
        self.catalog.save_routing(state)
        self.state = state
        self.condition.notify_all()

    def status(self):
        with self.condition:
            return {**self.state, "error": self.error}

    def request(self, shards):
        if not self.token:
            raise RebalanceError("Rebalancing requires the internal shared token")
        with self.condition:
            active = self.state["active"]
            change = self.state["change"]
            if change:
                if change["target"] == shards:
                    return self.status()
                raise RebalanceError("Another ownership change is in progress")
            if shards == active:
                return self.status()
            baseline = set(self.topology.active_shards)
            if (len(baseline) != 2 or not baseline <= set(shards) <= self.topology.shards.keys()
                    or sorted((len(active), len(shards))) != [2, 3]
                    or len(set(active) ^ set(shards)) != 1):
                raise RebalanceError("Keep both baseline shards and add or remove one configured shard")
            change = {"source": active, "target": shards, "phase": "copy", "progress": {}}
            self._save({**self.state, "change": change})
            self.target_ring = ConsistentHashRing(shards)
            self.wake.set()
            return self.status()

    def owner(self, table, key):
        with self.condition:
            return self.ring.owner(table, key)

    @contextmanager
    def route(self, table, key, *, write):
        counters = self.writes if write else self.reads
        item = (table, key)
        with self.condition:
            def blocked():
                change = self.state["change"]
                return (change and change["phase"] == "fence"
                        and self.ring.owner(*item) != self.target_ring.owner(*item))

            if write and not self.condition.wait_for(lambda: not blocked(), timeout=5):
                raise RebalanceError("Ownership is changing; mutation was not dispatched")
            generation = self.state["generation"]
            owner = self.ring.owner(*item)
            admission = (generation, item)
            counters[admission] += 1
        try:
            yield owner, generation
        finally:
            with self.condition:
                counters[admission] -= 1
                if not counters[admission]:
                    del counters[admission]
                self.condition.notify_all()

    def start(self):
        if self.token and self.worker is None:
            self.worker = Thread(target=self._run, name="shard-rebalance", daemon=True)
            self.worker.start()

    def close(self):
        self.stop.set()
        self.wake.set()
        if self.worker:
            self.worker.join()

    def _run(self):
        while not self.stop.is_set():
            if self.state["change"]:
                try:
                    self.advance()
                except Exception as error:
                    if not self.stop.is_set():
                        with self.condition:
                            self.error = str(error)
                        log_event("rebalance_waiting", reason=str(error))
                else:
                    with self.condition:
                        self.error = None
            self.wake.wait(1)
            self.wake.clear()

    def _open(self, address, path, payload=None):
        if self.stop.is_set():
            raise RebalanceError("Coordinator is stopping")
        headers = {"X-Repair-Token": self.token, "Content-Type": "application/json"}
        data = None if payload is None else json.dumps(payload, allow_nan=False).encode()
        try:
            return urlopen(Request(f"{address}/internal/rebalance/{path}", data=data, headers=headers), timeout=10)
        except HTTPError as error:
            with error:
                detail = error.read(2048).decode(errors="replace")
            raise RebalanceError(f"{path} rejected at {address}: HTTP {error.code} {detail}") from error
        except OSError as error:
            raise RebalanceError(f"{path} unavailable at {address}: {error}") from error

    def _call(self, address, path, payload=None):
        with self._open(address, path, payload) as response:
            return json.load(response)

    @contextmanager
    def _stream(self, address, path):
        with self._open(address, path) as response:
            def rows():
                for line in response:
                    if self.stop.is_set():
                        raise RebalanceError("Coordinator is stopping")
                    row = json.loads(line)
                    if row == {"end": True}:
                        return
                    yield row
                raise RebalanceError(f"Incomplete {path} stream")
            yield rows()

    def _save_change(self, **updates):
        with self.condition:
            self._save({**self.state, "change": {**self.state["change"], **updates}})

    def _wait_for(self, predicate, message):
        if not self.condition.wait_for(lambda: self.stop.is_set() or predicate(), timeout=5):
            raise RebalanceError(message)
        if self.stop.is_set():
            raise RebalanceError("Coordinator is stopping")

    def _replica_addresses(self, shards):
        replicas = {}
        leaders = {}
        for shard in sorted(shards):
            ready = dict(self.ready_replicas(shard))
            if len(ready) != 3:
                raise RebalanceError(f"{shard} needs three ready replicas")
            replicas[shard] = list(ready.values())
            leaders[shard] = ready[self.topology.leader(shard).replica_id]
        return replicas, leaders

    def advance(self):
        """Run or resume the durable handoff. The background worker is the sole caller."""
        change = self.state["change"]
        if not change:
            return
        old = ConsistentHashRing(change["source"])
        new = ConsistentHashRing(change["target"])
        source_generation = self.state["generation"] - (change["phase"] == "cleanup")
        generation = source_generation + 1
        replicas, leaders = self._replica_addresses(set(change["source"]) | set(change["target"]))

        def configure(phase):
            fence = {"generation": generation, "source": change["source"],
                     "target": change["target"], "phase": phase}
            for addresses in replicas.values():
                for address in addresses:
                    self._call(address, "fence", fence)

        def destination(shard, row):
            item = row["table_name"], row["key"]
            target = new.owner(*item)
            return target if old.owner(*item) == shard and target != shard else None

        def apply(shard, row, action):
            return self._call(leaders[shard], action, {"generation": generation, **row})

        def checkpoint(address):
            return self._call(address, "checkpoint")["next_offset"]

        def verify_boundary(shard):
            boundary = checkpoint(leaders[shard])
            deadline = time.monotonic() + 5
            while any(checkpoint(address) < boundary for address in replicas[shard]):
                if self.stop.wait(0.1) or time.monotonic() >= deadline:
                    raise RebalanceError(f"{shard} replicas have not reached offset {boundary}")

        configure(change["phase"])
        progress = dict(change["progress"])
        for shard in change["source"]:
            if shard in progress:
                continue
            with self._stream(leaders[shard], "snapshot") as rows:
                start = next(rows)["next_offset"]
                for row in rows:
                    if target := destination(shard, row):
                        apply(target, row, "import")
            progress[shard] = start
            self._save_change(progress=dict(progress))

        if change["phase"] != "cleanup":
            # Catch up while writes are still flowing, then repeat to a fenced boundary.
            def catch_up():
                for shard in change["source"]:
                    end = checkpoint(leaders[shard])
                    with self._stream(leaders[shard], f"events/{progress[shard]}/{end}") as rows:
                        for row in rows:
                            if target := destination(shard, row):
                                apply(target, row, "import")
                    progress[shard] = end
                    self._save_change(progress=dict(progress))

            if change["phase"] == "copy":
                catch_up()
                self._save_change(phase="fence")
                configure("fence")
            with self.condition:
                self._wait_for(lambda: not any(
                    gen == source_generation and old.owner(*item) != new.owner(*item)
                    for gen, item in self.writes
                ), "Previous writes are still in flight")
            catch_up()
            for shard in change["target"]:
                verify_boundary(shard)
            for shard in change["source"]:
                with self._stream(leaders[shard], "snapshot") as rows:
                    next(rows)
                    for row in rows:
                        if target := destination(shard, row):
                            for address in replicas[target]:
                                actual = self._call(address, f"state/{row['table_name']}/{row['key']}")
                                if actual != row["state"]:
                                    raise RebalanceError("Imported state differs from the fenced source")
            with self.condition:
                self._save({"generation": generation, "active": change["target"],
                            "change": {**self.state["change"], "phase": "cleanup"}})
                self.ring = new
            configure("cleanup")

        with self.condition:
            self._wait_for(lambda: not any(gen == source_generation for gen, _ in self.reads),
                           "Previous reads are still in flight")
        for shard in change["source"]:
            with self._stream(leaders[shard], "snapshot") as rows:
                next(rows)
                for row in rows:
                    if destination(shard, row):
                        apply(shard, row, "retire")
            verify_boundary(shard)
        with self.condition:
            self._save({**self.state, "change": None})
            self.target_ring = None
