"""Multi-agent orchestration: a role DAG that cannot self-verify.

Generic planner/executor/verifier patterns, reimplemented.  Nodes
declare a role and dependencies; the graph must be acyclic; ready
waves expose safe parallelism; a node's result is verified only
with citations; and the actor who produced a node can never be the
actor who verifies it (anti-collapse: agreement with yourself is
not consensus, and one model family voting repeatedly is one vote).
"""
import re

from ._common import (NEVER_ALWAYS, JsonStore, PatternError,
                      check_risk, clean, effective_risk, now,
                      require_human, verified_claim)

__all__ = ["RoleDAG", "ROLES"]

ROLES = ("planner", "researcher", "executor", "verifier",
         "critic", "synthesizer")


class RoleDAG:
    def __init__(self, path, trusted_registry=None,
                 allow_unpinned_sources=False):
        self.store = JsonStore(path, "domain-dag")
        self.trusted_registry = trusted_registry
        self.allow_unpinned = allow_unpinned_sources

    def create(self, title, ts=None):
        item = {"id": self.store.next_id("dag"), "status": "open",
                "title": clean(title, "title"), "nodes": {},
                "created_at": now(ts)}
        return self.store.put(item, "dag.create", ts=ts)

    def add_node(self, dag_id, node_id, role, task, depends_on=None,
                 risk="read", max_retries=1, ts=None):
        if role not in ROLES:
            raise PatternError(f"role must be one of {ROLES}")
        declared = check_risk(risk)
        risk = effective_risk(declared, role, task, node_id)
        item = self.store.get(dag_id)
        node_id = clean(node_id, "node_id", 100)
        if node_id in item["nodes"]:
            raise PatternError(f"duplicate node: {node_id}")
        deps = list(depends_on or [])
        for dep in deps:
            if dep == node_id:
                raise PatternError("a node cannot depend on itself")
            if dep not in item["nodes"]:
                raise PatternError(f"unknown dependency: {dep}")
        if not isinstance(max_retries, int) \
                or isinstance(max_retries, bool) \
                or not 0 <= max_retries <= 5:
            raise PatternError("max_retries must be an int 0..5")
        item["nodes"][node_id] = {
            "node_id": node_id, "role": role,
            "task": clean(task, "task"), "depends_on": deps,
            "risk": risk, "declared_risk": declared,
            "status": "pending", "attempts": 0,
            "max_retries": max_retries, "producer": None,
            "verifier": None, "claims": []}
        self._assert_acyclic(item["nodes"])
        self.store.put(item, "dag.node", ts=ts)
        return item["nodes"][node_id]

    @staticmethod
    def _assert_acyclic(nodes):
        visiting, done = set(), set()

        def visit(node_id):
            if node_id in done:
                return
            if node_id in visiting:
                raise PatternError("dependency cycle detected")
            visiting.add(node_id)
            for dep in nodes[node_id]["depends_on"]:
                visit(dep)
            visiting.discard(node_id)
            done.add(node_id)

        for node_id in nodes:
            visit(node_id)

    def waves(self, dag_id):
        """Topological levels: nodes in one wave may run in parallel."""
        nodes = self.store.get(dag_id)["nodes"]
        self._assert_acyclic(nodes)
        placed, waves = set(), []
        while len(placed) < len(nodes):
            wave = sorted(n for n, node in nodes.items()
                          if n not in placed and all(
                              d in placed
                              for d in node["depends_on"]))
            if not wave:  # pragma: no cover - acyclic guard above
                raise PatternError("dependency cycle detected")
            waves.append(wave)
            placed.update(wave)
        return waves

    def ready(self, dag_id):
        nodes = self.store.get(dag_id)["nodes"]
        return sorted(
            n for n, node in nodes.items()
            if node["status"] in ("pending", "failed")
            and node["attempts"] <= node["max_retries"]
            and all(nodes[d]["status"] == "verified"
                    for d in node["depends_on"]))

    def blocked(self, dag_id):
        nodes = self.store.get(dag_id)["nodes"]
        return sorted(
            n for n, node in nodes.items()
            if node["status"] in ("pending", "failed")
            and any(nodes[d]["status"] in ("failed", "exhausted")
                    and nodes[d]["attempts"]
                    > nodes[d]["max_retries"]
                    for d in node["depends_on"]))

    def record_result(self, dag_id, node_id, producer, claims,
                      success=True, ts=None):
        item = self.store.get(dag_id)
        node = item["nodes"].get(node_id)
        if node is None:
            raise PatternError(f"unknown node: {node_id}")
        if node_id not in self.ready(dag_id):
            raise PatternError(
                "node is not ready (dependencies unverified or "
                "retries exhausted)")
        producer = clean(producer, "producer", 200)
        node["attempts"] += 1
        node["producer"] = producer
        if not success:
            node["status"] = "exhausted" \
                if node["attempts"] > node["max_retries"] \
                else "failed"
            node["claims"] = []
        else:
            if not isinstance(claims, list) or not claims:
                raise PatternError(
                    "a successful node needs cited claims; "
                    "bare success is not evidence")
            node["claims"] = [
                verified_claim(
                    claim.get("text", ""), claim.get("citations"),
                    trusted_registry=self.trusted_registry,
                    allow_unpinned_sources=self.allow_unpinned,
                    ts=ts)
                for claim in claims]
            if any(c["status"] != "verified"
                   for c in node["claims"]):
                raise PatternError(
                    "node claims are cited but not verified "
                    "(semantic binding failed); bare citation "
                    "does not produce a node")
            node["status"] = "produced"
        self.store.put(item, "dag.result", ts=ts)
        return node

    @staticmethod
    def _identity(name):
        # Alias-resistant identity (P1-4): "alice", "agent-alice"
        # and "agent-alice-2" are one actor for anti-collapse.
        tokens = [t for t in re.findall(r"[a-z]+", name.lower())
                  if t not in ("agent", "bot", "ai", "model",
                               "worker", "role")]
        return "-".join(tokens) or name.lower()

    def verify_node(self, dag_id, node_id, verifier, accept=True,
                    ts=None, provenance=None):
        item = self.store.get(dag_id)
        node = item["nodes"].get(node_id)
        if node is None or node["status"] != "produced":
            raise PatternError("only a produced node can be verified")
        verifier = clean(verifier, "verifier", 200)
        if node.get("risk") in NEVER_ALWAYS:
            # Hard-floor nodes need a human stamp to verify
            # (P1-4): a spending node was verifiable by any
            # second string identity.
            require_human(
                provenance, "domains_orchestration",
                "verify a hard-floor DAG node",
                target=f"{dag_id}:{node_id}",
                payload={"action": "verify_dag_node",
                         "dag_id": dag_id, "node_id": node_id,
                         "verifier": verifier,
                         "accept": bool(accept),
                         "producer": node.get("producer"),
                         "risk": node.get("risk"),
                         "task": node.get("task"),
                         "claims": node.get("claims")})
        if self._identity(verifier) == \
                self._identity(node["producer"] or ""):
            raise PatternError(
                "anti-collapse: producer cannot verify its own "
                "node; agreement with yourself is not consensus")
        node["verifier"] = verifier
        node["status"] = "verified" if accept else "failed"
        if not accept:
            node["claims"] = []
        self.store.put(item, "dag.verify", ts=ts)
        return node

    def critical_path_length(self, dag_id):
        nodes = self.store.get(dag_id)["nodes"]
        memo = {}

        def depth(node_id):
            if node_id not in memo:
                deps = nodes[node_id]["depends_on"]
                memo[node_id] = 1 + max(
                    (depth(d) for d in deps), default=0)
            return memo[node_id]

        return max((depth(n) for n in nodes), default=0)

    def verify_audit(self):
        return self.store.audit.verify()
