"""Workflow automation: gated recipes, dry-run before any run.

Generic recipe/step automation patterns, reimplemented.  A recipe
is a small DAG of connector steps; a human enables it; every run
starts as a dry-run plan listing exactly which steps will ask;
hard-floor steps (spending/public/irreversible) ask on every run,
no recipe can pre-approve them; execution is the host connectors'
seam and each completed step leaves a receipt hash.
"""
from ._common import (NEVER_ALWAYS, JsonStore, PatternError,
                      SEAM_LABEL, check_risk, clean,
                      effective_risk, fingerprint, now,
                      require_human, sha256_text)

__all__ = ["WorkflowRecipes"]


class WorkflowRecipes:
    def __init__(self, path):
        self.store = JsonStore(path, "domain-workflows")

    def define_recipe(self, name, steps, ts=None):
        name = clean(name, "recipe name", 200)
        if not isinstance(steps, list) or not steps:
            raise PatternError("a recipe needs at least one step")
        seen, clean_steps = set(), []
        for step in steps:
            if not isinstance(step, dict):
                raise PatternError("each step must be an object")
            step_id = clean(step.get("id", ""), "step id", 100)
            if step_id in seen:
                raise PatternError(f"duplicate step: {step_id}")
            deps = list(step.get("depends_on") or [])
            for dep in deps:
                if dep not in seen:
                    raise PatternError(
                        f"step {step_id} depends on unknown or "
                        f"later step {dep} (recipes are acyclic "
                        "by construction)")
            declared = check_risk(step.get("risk", "read"))
            connector = clean(step.get("connector", ""),
                              "connector", 100)
            action = clean(step.get("action", ""), "action", 100)
            risk = effective_risk(declared, connector, action,
                                  step_id)
            seen.add(step_id)
            clean_steps.append({
                "id": step_id, "connector": connector,
                "action": action, "risk": risk,
                "declared_risk": declared, "depends_on": deps,
                "gate": "ask" if risk in NEVER_ALWAYS
                or risk in ("send", "delete", "write") else "allow"})
        item = {"id": self.store.next_id("recipe"),
                "status": "disabled", "name": name,
                "steps": clean_steps, "created_at": now(ts)}
        return self.store.put(item, "workflow.define", ts=ts)

    def set_enabled(self, recipe_id, enabled, provenance, ts=None):
        item = self.store.get(recipe_id)
        require_human(
            provenance, "domains_workflow",
            "enable/disable a workflow recipe",
            target=str(recipe_id),
            payload={"action": "set_workflow_enabled",
                     "recipe_id": recipe_id,
                     "enabled": bool(enabled),
                     "recipe_sha256": fingerprint(
                         {"name": item.get("name"),
                          "steps": item.get("steps")})})
        item["status"] = "enabled" if enabled else "disabled"
        return self.store.put(item, "workflow.enable", ts=ts)

    def dry_run(self, recipe_id):
        item = self.store.get(recipe_id)
        return {"recipe": item["id"], "name": item["name"],
                "enabled": item["status"] == "enabled",
                "execution": SEAM_LABEL,
                "plan": [{"step": s["id"], "connector":
                          s["connector"], "action": s["action"],
                          "risk": s["risk"], "gate": s["gate"],
                          "depends_on": s["depends_on"]}
                         for s in item["steps"]],
                "asks": [s["id"] for s in item["steps"]
                         if s["gate"] == "ask"],
                "rule": "hard-floor steps ask on every run; no "
                        "recipe pre-approves them"}

    def start_run(self, recipe_id, ts=None):
        recipe = self.store.get(recipe_id)
        if recipe["status"] != "enabled":
            raise PatternError(
                "recipe is disabled; a human must enable it first")
        item = {"id": self.store.next_id("workflow-run"),
                "status": "running", "recipe": recipe_id,
                "steps": {s["id"]: dict(s, state="pending",
                                        receipt_sha256=None)
                          for s in recipe["steps"]},
                "started_at": now(ts)}
        return self.store.put(item, "workflow.run", ts=ts)

    def next_steps(self, run_id):
        run = self.store.get(run_id)
        return sorted(
            step_id for step_id, step in run["steps"].items()
            if step["state"] in ("pending", "approved")
            and all(run["steps"][d]["state"] == "done"
                    for d in step["depends_on"]))

    def approve_step(self, run_id, step_id, provenance, ts=None):
        run = self.store.get(run_id)
        step = run["steps"].get(step_id)
        if step is None or step["state"] != "pending":
            raise PatternError("only a pending step can be approved")
        if step["gate"] != "ask":
            raise PatternError("step does not need approval")
        require_human(
            provenance, "domains_workflow",
            "approve a workflow step", target=str(run_id),
            payload={"action": "approve_workflow_step",
                     "run_id": run_id, "step_id": step_id,
                     "connector": step.get("connector"),
                     "step_action": step.get("action"),
                     "risk": step.get("risk")})
        step["state"] = "approved"
        self.store.put(run, "workflow.approve", ts=ts)
        return step

    def complete_step(self, run_id, step_id, receipt_text, ts=None):
        run = self.store.get(run_id)
        step = run["steps"].get(step_id)
        if step is None:
            raise PatternError(f"unknown step: {step_id}")
        if step_id not in self.next_steps(run_id):
            raise PatternError("step is not ready (dependencies)")
        if step["gate"] == "ask" and step["state"] != "approved":
            raise PatternError(
                "gated step needs human approval before completion")
        receipt_text = clean(receipt_text, "receipt_text", 20000)
        step["state"] = "done"
        step["receipt_sha256"] = sha256_text(receipt_text)
        if all(s["state"] == "done" for s in run["steps"].values()):
            run["status"] = "done"
        self.store.put(run, "workflow.step", ts=ts)
        return step

    def verify_audit(self):
        return self.store.audit.verify()
