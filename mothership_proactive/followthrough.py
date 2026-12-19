"""Follow-through: anticipate, prepare checked options, then ask.

The proactive move is not "ask the human what to do" — it is
prepare the plausible next steps, check each one (evidence,
reversibility, risk), rank them, and only then present a tap
decision whose options are already verified as far as they can
be. Asking with unprepared options is refused: if fewer than two
options pass their checks, there is nothing honest to present yet.

Preparation itself never executes the option. Execution stays with
the host, behind the permission gate: a tap answers the ask for
exactly that option once; spending / public / irreversible options
are always-ask, so the tap is the ask being answered — never a
remembered rule — and a remembered ``deny`` still blocks.
"""
from mothership_trust.decisions import DecisionStore
from mothership_surfaces._common import require_citation_support

from mothership_domains._common import effective_risk

from ._common import (NEVER_ALWAYS, RISKS, JsonStore, PatternError,
                      budget_lock, clean, now, verify_citations)
from .permissions import PermissionGate

_RISK_ORDER = {risk: i for i, risk in enumerate(RISKS)}

# Deterministic anticipation rules: signal kind -> preparation the
# engine suggests (never executes). Unknown signals suggest
# nothing rather than inventing work.
ANTICIPATION_RULES = {
    "goal_overdue": "prepare reschedule / shrink / cancel options "
                    "with evidence before asking",
    "goal_due_soon": "prepare the next concrete step and check "
                     "what it needs",
    "handoff_failed": "prepare retry-with-fix / reassign / drop "
                      "options from the failure record",
    "handoff_done": "prepare the follow-on step the result "
                    "implies, with its citations attached",
    "board_message": "prepare a drafted reply / task options; "
                     "sending still asks",
    "file_changed": "prepare a diff summary and affected-checks "
                    "options",
    "decision_open": "re-present the prepared options once, "
                     "then stay quiet until expiry",
    "curiosity_answered": "prepare what the finding changes: "
                          "options with the finding cited",
}


class FollowThrough:
    label = "prepares and presents; execution is the host's, " \
            "behind the permission gate"

    def __init__(self, directory, trusted_registry=None,
                 allow_unpinned_sources=False):
        import pathlib
        root = pathlib.Path(directory)
        root.mkdir(parents=True, exist_ok=True)
        with budget_lock(root / "followthrough.json"):
            self.store = JsonStore(root / "followthrough.json",
                                   "proactive_followthrough")
            self.decisions = DecisionStore(root / "decisions.json")
            self.permissions = PermissionGate(
                root / "approvals.json")
        self.trusted_registry = trusted_registry
        self.allow_unpinned_sources = allow_unpinned_sources

    # -- anticipation ---------------------------------------------------
    def anticipate(self, signals):
        """Map observed signals to suggested preparations.

        Pure and deterministic: same signals, same suggestions,
        each labelled with the signal that triggered it."""
        suggestions = []
        for signal in signals or []:
            if not isinstance(signal, dict):
                raise PatternError("signals must be dicts")
            kind = signal.get("kind")
            if kind in ANTICIPATION_RULES:
                suggestions.append({
                    "signal": kind,
                    "title": signal.get("title") or kind,
                    "prepare": ANTICIPATION_RULES[kind],
                    "executes": False})
        return suggestions

    # -- prepare checked options -----------------------------------------
    # A checked option is a claim about the world (price,
    # availability) with a shelf life: present() refuses checks
    # older than this (v0.6.0 lane C, C-04).
    CHECK_TTL_SECONDS = 900.0

    def prepare(self, question, options, checker=None, ts=None,
                check_ttl_seconds=None):
        """Check and rank candidate options before any asking.

        Each option: {label, connector, action, risk, reversible}.
        ``checker(option)`` (host seam: price/availability/evidence
        lookup) returns {checked: bool, note, citations}. Without
        a checker an option is honestly ``checked: False`` — the
        engine never claims a check it did not run. Citations a
        checker returns are verified verbatim or the option is
        marked unchecked with the reason."""
        question = clean(question, "question", 500)
        if not isinstance(options, list) or len(options) < 2:
            raise PatternError("prepare needs >= 2 candidate options")
        ttl = self.CHECK_TTL_SECONDS \
            if check_ttl_seconds is None else check_ttl_seconds
        if isinstance(ttl, bool) \
                or not isinstance(ttl, (int, float)) \
                or not (0 < ttl <= 86400):
            raise PatternError(
                "check_ttl_seconds must be within (0, 86400]")
        prepared = []
        labels = set()
        for raw in options:
            if not isinstance(raw, dict):
                raise PatternError("options must be dicts")
            label = clean(raw.get("label"), "option label", 200)
            # v0.6.9 lane D: labels differing only by case/
            # whitespace/unicode form are one tap target, not
            # two distinguishable options.
            from mothership_trust.firewall import normalize_key
            if normalize_key(label) in labels:
                raise PatternError(f"duplicate option label {label!r}")
            labels.add(normalize_key(label))
            declared = raw.get("risk")
            if declared not in RISKS:
                raise PatternError(
                    f"option {label!r}: risk must be one of {RISKS} "
                    "(unknown risk is refused, not guessed)")
            # v0.6.3 P2: bool("false") is True -- a stringly
            # reversible flag presented an irreversible option as
            # reversible. Strict bool or refuse.
            if not isinstance(raw.get("reversible", False), bool):
                raise PatternError(
                    f"option {label!r}: reversible must be a bool")
            connector = clean(raw.get("connector"),
                              "connector", 120)
            action = clean(raw.get("action"), "action", 120)
            # Deterministic floor (P1-4): "Wire $1000" via
            # bank/transfer labelled read is spending.
            risk = effective_risk(declared, connector, action,
                                  label)
            option = {
                "label": label, "connector": connector,
                "action": action, "risk": risk,
                "declared_risk": declared,
                "reversible": bool(raw.get("reversible", False)),
                "always_ask": risk in NEVER_ALWAYS,
                "checked": False, "checked_unproven": False,
                "check_note": "no checker supplied",
                "checked_at": None, "check_expires_at": None,
                "citations": []}
            if checker is not None:
                try:
                    result = checker(dict(option)) or {}
                    if not isinstance(result, dict):
                        raise PatternError(
                            "checker must return an object")
                except Exception as exc:
                    result = {"checked": False,
                              "note": f"checker failed: "
                                      f"{type(exc).__name__}: {exc}"}
                option["check_note"] = str(
                    result.get("note") or "")[:500]
                citations = result.get("citations") or []
                if citations:
                    try:
                        option["citations"] = verify_citations(
                            citations,
                            trusted_registry=self.trusted_registry,
                            allow_unpinned_sources=
                            self.allow_unpinned_sources, ts=ts)
                        # C-04: verbatim is not relevance. The
                        # quote must support THIS option's
                        # label/detail -- "the weather is sunny"
                        # cannot check "Book train A".
                        detail = str(result.get("detail")
                                     or raw.get("detail")
                                     or "")[:500]
                        option["support"] = \
                            require_citation_support(
                                f"{label} {detail}".strip(),
                                option["citations"],
                                f"option {label!r}")
                    except PatternError as exc:
                        option["check_note"] = \
                            f"evidence refused: {exc}"[:500]
                        option["citations"] = []
                        result = {"checked": False}
                # Checked means evidence-checked (P1-4): a
                # checker asserting checked=True with no verified
                # citation is checked_unproven and is never
                # presented as ready.
                # v0.6.4 lane B: strict bool — checked="false"
                # (truthy string) presented an unchecked option
                # as checked, same class as reversible (v0.6.3).
                claimed = result.get("checked") is True and not \
                    option["check_note"].startswith(
                        "evidence refused")
                option["checked"] = claimed and bool(
                    option["citations"])
                if option["checked"]:
                    option["checked_at"] = now(ts)
                    option["check_expires_at"] = now(ts) + ttl
                option["checked_unproven"] = claimed and not \
                    option["citations"]
                if option["checked_unproven"]:
                    option["check_note"] = (
                        option["check_note"] + " "
                        "[checked_unproven: no verified "
                        "citation]").strip()
            prepared.append(option)
        prepared.sort(key=lambda o: (not o["checked"],
                                     _RISK_ORDER[o["risk"]],
                                     not o["reversible"],
                                     o["label"]))
        item = {"id": self.store.next_id("prep"),
                "question": question, "options": prepared,
                "status": "prepared", "created_at": now(ts),
                "decision_id": None}
        return self.store.put(item, "followthrough_prepared", ts=ts)

    def present(self, prepared_id, expires_at=None, ts=None):
        # v0.6.3 P1: parallel presents minted two tap decisions
        # for one prepared set; the orphan stayed answerable.
        with budget_lock(self.store):
            return self._present_locked(prepared_id,
                                        expires_at=expires_at, ts=ts)

    def _present_locked(self, prepared_id, expires_at=None,
                        ts=None):
        """Present checked options as a tap decision.

        Refused when fewer than two options are checked — asking
        before preparing is exactly the failure this lane removes.
        """
        item = self.store.get(prepared_id)
        if item["status"] != "prepared":
            raise PatternError(f"{prepared_id} is {item['status']}")
        # C-04 freshness: a check is only as good as its TTL.
        # Options checked before checked_at existed, or whose
        # check has expired, are withheld as stale -- re-prepare
        # instead of presenting yesterday's price as checked.
        moment = now(ts)
        # Freshness has a lower bound too (v0.6.4 lane B): a
        # check timestamped in the future is not fresh now.
        checked = [o for o in item["options"] if o["checked"]
                   and o.get("checked_at") is not None
                   and o.get("check_expires_at") is not None
                   and o["checked_at"] <= moment
                   <= o["check_expires_at"]]
        stale = [o["label"] for o in item["options"]
                 if o["checked"] and o not in checked]
        if len(checked) < 2:
            raise PatternError(
                f"only {len(checked)} freshly checked option(s)"
                + (f" (stale check withheld: {stale}; "
                   "re-prepare)" if stale else "")
                + ": prepare more before asking (unchecked "
                "options are never presented as ready)")
        decision = self.decisions.present(
            item["question"], [o["label"] for o in checked],
            expires_at=expires_at, ts=ts)
        item.update(status="presented", decision_id=decision["id"])
        self.store.put(item, "followthrough_presented", ts=ts)
        return {"prepared_id": prepared_id,
                "decision_id": decision["id"],
                "question": item["question"],
                "options": checked,
                "unchecked_withheld": [o["label"]
                                       for o in item["options"]
                                       if o not in checked]}

    def answer(self, prepared_id, choice, answered_by,
               provenance=None, ts=None):
        with budget_lock(self.store):
            return self._answer_locked(prepared_id, choice,
                                       answered_by,
                                       provenance=provenance, ts=ts)

    def _answer_locked(self, prepared_id, choice, answered_by,
                       provenance=None, ts=None):
        """Record the human's tap; return the execution verdict.

        The tap is single-use (DecisionStore refuses a second
        answer). ``authorized`` is True only for the chosen,
        checked option and only when no remembered deny blocks
        it; the host still executes through its gated connector.
        """
        item = self.store.get(prepared_id)
        if item["status"] != "presented":
            raise PatternError(f"{prepared_id} is {item['status']}, "
                               "not presented")
        # v0.6.3 P2: unknown choice raised bare StopIteration and
        # a withheld (unchecked) choice reached the permission
        # peek; both are named refusals before any stamp is spent.
        option = next((o for o in item["options"]
                       if o["label"] == choice), None)
        if option is None:
            raise PatternError(f"unknown option {choice!r}")
        moment = now(ts)
        if not option["checked"] or \
                option.get("checked_at") is None or \
                option.get("check_expires_at") is None or \
                not option["checked_at"] <= moment \
                <= option["check_expires_at"]:
            raise PatternError(
                f"option {choice!r} was not presented as freshly "
                "checked; refusing the tap")
        # Permission check peeks (consume=False) BEFORE the
        # decision answer consumes the single-use stamp;
        # otherwise the spent nonce fails the peek and no
        # legitimate tap could ever authorize (v0.6.0).
        permission = self.permissions.decide(
            option["connector"], option["action"], option["risk"],
            provenance=provenance, ts=ts)
        decision = self.decisions.answer(
            item["decision_id"], choice, answered_by, ts=ts,
            provenance=provenance)
        if permission["decision"] == "deny":
            authorized, reason = False, \
                f"remembered deny blocks execution: " \
                f"{permission['reason']}"
        elif option["always_ask"]:
            authorized, reason = True, \
                f"{option['risk']} always asks; this explicit tap " \
                "answered the ask for this option once"
        else:
            authorized, reason = True, \
                "human tap chose this checked option"
        item.update(status="answered", choice=choice,
                    authorized=authorized)
        self.store.put(item, "followthrough_answered", ts=ts)
        return {"prepared_id": prepared_id,
                "decision_id": decision["id"], "choice": choice,
                "option": option, "authorized": authorized,
                "reason": reason, "permission": permission,
                "executes": False,
                "label": "host executes through its gated connector"}

    def open_decisions(self, ts=None):
        return self.decisions.open_decisions(ts=ts)

    def verify_audit(self):
        return self.store.verify_audit() \
            and self.decisions.verify_audit() \
            and self.permissions.verify_audit()
