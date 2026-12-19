"""Curiosity engine: measured exploration, no consciousness claims.

A deterministic background lane that notices what does not add up —
contradictions (same key, rival values), anomalies (a value far from
its peers), evidence gaps (a claim with no citation) — and turns them
into a prioritised question queue with competing hypotheses and an
investigation plan. Safety bounds are structural:

- exploration budget: a hard cap on questions investigated per run;
  when it is spent, the engine stops, however interesting the rest;
- stop-when-sufficient: a question closes once verified evidence
  reaches the sufficiency threshold, not when curiosity runs out;
- proof-carrying findings: a finding enters only with verbatim
  citations verified at write time — an uncited "discovery" is
  refused, exactly like an uncited plan step;
- background and switchable: ``enabled=False`` makes every entry
  point a no-op; the engine never touches the main task's state, it
  only reads observations handed to it and writes its own queue;
- no consciousness language anywhere: this is anomaly detection plus
  a queue, and the docs say so.

Observations are dicts: {key, value, citations?, source?}. Numeric
values enable anomaly detection (median absolute deviation).
"""
import math
import re
import statistics
import threading

from ._patterns import JsonStore, PatternError, now, verify_citations
from .firewall import normalize_key

KINDS = ("contradiction", "anomaly", "evidence_gap")
# Hard caps (v0.5.3 lane C): the exploration budget is a ceiling,
# not a suggestion — validated types, audit-derived spend, stale
# instances re-read before spending, bounded queue/input.
MAX_BUDGET = 100000
MAX_OPEN_QUESTIONS = 1000
MAX_OBSERVATIONS = 10000
MAX_CITATIONS = 100


def _distinct_citations(verified):
    """Sufficiency counts distinct evidence, not copies of it.

    Lane N probe D1: the same verified citation submitted twice
    met a sufficiency threshold of 2 and closed the question.
    D-10: overlapping slices of one line ("auth ttl = 60
    seconds" / "ttl = 60 seconds exactly" from one source) are
    one piece of evidence, not two.
    """
    seen, distinct = set(), []
    for cit in verified:
        identity = (normalize_key(cit.get("source_ref")),
                    cit.get("quote_sha256"))
        if identity in seen:
            continue
        quote = normalize_key(cit.get("quote"))
        overlap = False
        for other in distinct:
            if normalize_key(other.get("source_ref")) != identity[0]:
                continue
            other_quote = normalize_key(other.get("quote"))
            if quote in other_quote or other_quote in quote:
                overlap = True
                break
            # Shared long token run from the same source = slices
            # of one line, however trimmed.
            qt = set(re.findall(r"[^\W_]+", quote))
            ot = set(re.findall(r"[^\W_]+", other_quote))
            # Rival values are distinct evidence, not overlap.
            if {t for t in qt if any(c.isdigit() for c in t)} \
                    != {t for t in ot
                        if any(c.isdigit() for c in t)}:
                continue
            # Rival values (telegram vs email) each carry a
            # unique content token: distinct evidence, not
            # slices of one line.
            if (qt - ot) and (ot - qt):
                continue
            if qt and ot and len(qt & ot) / min(len(qt), len(ot)) >= 0.75:
                overlap = True
                break
        if overlap:
            continue
        seen.add(identity)
        distinct.append(cit)
    return distinct


def _bound_to_question(question, verified):
    """D-10: finding citations must name the question key.

    Two trusted citations about a ferry and a cafeteria do not
    answer an auth-TTL contradiction. At least one
    distinctive key token must appear in the quote (synonym
    phrasing like "report channel" for preferred_channel
    still binds; ferry/cafeteria quotes name no key token).
    """
    key_tokens = [t for t in re.split(
        r"[^a-z0-9]+", normalize_key(question.get("key")))
        if len(t) >= 2]
    if not key_tokens:
        return verified
    # v0.7.0 lane C (P1-8): EVERY distinctive key token must
    # appear in the citation. One token per citation let two
    # half-key quotes ("auth budget...", "ttl ferry...")
    # meet sufficiency for auth_ttl. Narrow synonyms mirror
    # the memory binder (preferred/report, db/database).
    synonyms = {"preferred": {"preferred", "report",
                              "default"},
                "default": {"default", "preferred"},
                "auth": {"auth", "authentication"},
                "db": {"db", "database"}}
    bound = []
    for cit in verified:
        quote_tokens = set(re.findall(
            r"[^\W_]+", normalize_key(cit.get("quote"))))
        if all(synonyms.get(t, {t}) & quote_tokens
               for t in key_tokens):
            bound.append(cit)
    return bound


class CuriosityEngine:
    def __init__(self, path, budget=10, sufficiency=2,
                 enabled=True, trusted_registry=None, allow_unpinned_sources=False):
        if isinstance(budget, bool) or not isinstance(budget, int) \
                or not 0 <= budget <= MAX_BUDGET:
            raise PatternError(
                f"budget must be an int 0-{MAX_BUDGET}")
        if isinstance(sufficiency, bool) \
                or not isinstance(sufficiency, int) \
                or not 1 <= sufficiency <= MAX_CITATIONS:
            raise PatternError(
                f"sufficiency must be an int 1-{MAX_CITATIONS}")
        if not isinstance(enabled, bool):
            raise PatternError("enabled must be a bool")
        self.path = path
        self.store = JsonStore(path, "curiosity_question")
        self.trusted_registry = trusted_registry
        self.allow_unpinned_sources = allow_unpinned_sources
        # D-10: the budget cap persists in the sealed store;
        # reopening with a larger constructor budget does not
        # refund exploration. Raising it is human-gated
        # (set_budget). A smaller constructor budget still caps.
        stored_cap = self.store.data.get("budget_cap")
        if isinstance(stored_cap, int) \
                and not isinstance(stored_cap, bool) \
                and stored_cap >= 0:
            budget = min(budget, stored_cap)
        else:
            self.store.data["budget_cap"] = budget
            self.store._save()
        self.budget = budget
        self.sufficiency = sufficiency
        self.enabled = enabled
        # Budget survives restarts: resetting it by rebooting would
        # make the cap meaningless. Spend is the max of the stored
        # counter and the audit-derived count, so editing
        # budget_spent down (even with a recomputed content hash)
        # cannot refund exploration.
        self.spent = self._derived_spent()

    _locks = {}
    _locks_guard = threading.Lock()

    def _budget_lock(self):
        # D-10: bare-engine race overspent budget=1 between two
        # instances; spend is serialised per store path.
        with CuriosityEngine._locks_guard:
            return CuriosityEngine._locks.setdefault(
                str(self.path), threading.RLock())

    def set_budget(self, budget, provenance=None):
        """Human-gated budget change (persisted cap)."""
        if isinstance(budget, bool) or not isinstance(budget, int) \
                or not 0 <= budget <= MAX_BUDGET:
            raise PatternError(
                f"budget must be an int 0-{MAX_BUDGET}")
        from .authority import is_human
        if not is_human(provenance, "curiosity_budget",
                        target=str(self.path),
                        payload={"budget": budget}):
            raise PatternError(
                "human authority stamp required to change the "
                "curiosity budget")
        with self._budget_lock():
            self._reload()
            self.budget = budget
            self.store.data["budget_cap"] = budget
            self.store._save()
            self.store.audit.append(
                "curiosity_budget_set", {"budget": budget})
        return self.status()

    def _derived_spent(self):
        stored = self.store.data.get("budget_spent", 0)
        if isinstance(stored, bool) \
                or not isinstance(stored, int) or stored < 0:
            stored = 0
        events = self.store.audit.entries() \
            if self.store.audit.verify() else []
        spent_events = [e for e in events
                        if e.get("event") == "curiosity_spent"]
        if spent_events:
            derived = len(spent_events)
        else:  # legacy store: insufficient + answered-with-spend
            derived = len([e for e in events if e.get("event")
                           == "curiosity_insufficient"])
            derived += len([
                q for q in self.store.all()
                if q.get("status") == "answered"
                and isinstance(q.get("finding"), dict)
                and "budget_spent" in q["finding"]])
        return max(stored, derived)

    def _reload(self):
        """Re-read the store so a stale second instance cannot
        spend the same budget unit twice."""
        previous = self.spent
        self.store = JsonStore(self.path, "curiosity_question")
        self.spent = max(previous, self._derived_spent())

    # -- detection -------------------------------------------------------
    def observe(self, observations, ts=None):
        """Detect and enqueue questions. Returns new questions."""
        if not self.enabled:
            return []
        self._reload()
        by_key = {}
        for obs in list(observations or [])[:MAX_OBSERVATIONS]:
            # Lane N probes D2/D3: malformed observations fail
            # closed with a named error (not AttributeError), and
            # keys are normalized like everywhere else -- "Auth.TTL"
            # vs "auth.ttl" is one key with rival values, not two
            # keys that never contradict each other.
            if not isinstance(obs, dict) \
                    or not normalize_key(obs.get("key")):
                raise PatternError(
                    "observation must be an object with a key")
            obs = dict(obs, key=normalize_key(obs["key"]))
            by_key.setdefault(obs["key"], []).append(obs)
        found = []
        for key, rows in sorted(by_key.items(), key=lambda kv: str(kv[0])):
            values = {str(r.get("value")) for r in rows}
            if len(values) > 1:
                found.append(self._enqueue(
                    "contradiction", key,
                    f"{key} has rival values {sorted(values)}",
                    priority=90, rows=rows, ts=ts))
            for row in rows:
                if not row.get("citations"):
                    found.append(self._enqueue(
                        "evidence_gap", key,
                        f"{key} = {row.get('value')} has no citation",
                        priority=70, rows=[row], ts=ts))
            numeric = [r["value"] for r in rows
                       if isinstance(r.get("value"), (int, float))
                       and not isinstance(r.get("value"), bool)
                       and math.isfinite(r["value"])]
            if len(numeric) >= 4:
                median = statistics.median(numeric)
                mad = statistics.median(
                    [abs(v - median) for v in numeric]) or 1e-9
                for row in rows:
                    value = row.get("value")
                    if isinstance(value, (int, float)) and \
                            not isinstance(value, bool) and \
                            math.isfinite(value) and \
                            abs(value - median) > 6 * mad:
                        found.append(self._enqueue(
                            "anomaly", key,
                            f"{key} = {value} is far from peer median "
                            f"{median} (MAD {mad})",
                            priority=60, rows=[row], ts=ts))
        return [q for q in found if q]

    def _enqueue(self, kind, key, question, priority, rows, ts=None):
        if len(self.queue()) >= MAX_OPEN_QUESTIONS:
            return None  # bounded queue: curiosity is not a DoS
        question = str(question)[:500]
        signature = f"{kind}:{key}:{question}"
        if any(q["signature"] == signature
               for q in self.store.all()):
            return None  # already asked; curiosity does not nag
        hypotheses = []
        if kind == "contradiction":
            values = sorted({str(r.get("value")) for r in rows})
            hypotheses = [f"{key} is really {v} (other value stale "
                          f"or wrong)" for v in values]
            hypotheses.append(f"{key} changed over time; both were "
                              "true when recorded")
        elif kind == "anomaly":
            hypotheses = ["measurement or transcription error",
                          "genuine outlier worth a decision"]
        else:
            hypotheses = ["claim is true but uncited",
                          "claim is unsupported and should not be used"]
        plan = ["find a verbatim source for each rival value",
                "check timestamps for supersede/contest",
                "record finding only with verified citations"]
        item = {"id": self.store.next_id("cur"), "kind": kind,
                "key": key, "question": question, "priority": priority,
                "hypotheses": hypotheses, "plan": plan,
                "signature": signature, "status": "open",
                "created_at": now(ts), "finding": None}
        return self.store.put(item, "curiosity_question", ts=ts)

    # -- investigation -----------------------------------------------------
    def queue(self):
        return sorted((q for q in self.store.all()
                       if q["status"] == "open"),
                      key=lambda q: (-(q["priority"]
                                        - 10 * q.get("attempts", 0)),
                                     q["id"]))

    def investigate_next(self, evidence_fn, ts=None):
        with self._budget_lock():
            return self._investigate_next_locked(evidence_fn, ts=ts)

    def _investigate_next_locked(self, evidence_fn, ts=None):
        """Spend one budget unit on the top question.

        ``evidence_fn(question)`` returns citations. With enough
        verified evidence the question closes as a proof-carrying
        finding; with too little it stays open and the budget is
        still spent (exploration is not free). Budget exhausted or
        engine disabled: returns None and does nothing."""
        if not self.enabled:
            return None
        self._reload()
        if self.spent >= self.budget:
            return None
        queue = self.queue()
        if not queue:
            return None
        question = queue[0]
        # Spend first, audit the spend, then explore: a crash or a
        # nested/re-entrant call still counts against the budget.
        self.spent += 1
        self.store.data["budget_spent"] = self.spent
        self.store._save()
        self.store.audit.append("curiosity_spent", {
            "id": question["id"], "spent": self.spent}, ts=ts)
        citations = (evidence_fn(question) or [])[:MAX_CITATIONS]
        verified_all = verify_citations(
            citations, required=False,
            trusted_registry=self.trusted_registry,
            allow_unpinned_sources=self.allow_unpinned_sources,
            ts=ts)
        verified = _distinct_citations(verified_all)
        bound = _bound_to_question(question, verified)
        # v0.6.9 lane D: sufficiency counts bound evidence
        # only. One bound citation padded with an unrelated
        # verified citation (a ferry timetable) used to meet
        # sufficiency=2 and close the question.
        if len(bound) >= self.sufficiency:
            question.update(status="answered", answered_at=now(ts),
                            finding={"citations": verified,
                                     "budget_spent": self.spent})
            self.store.put(question, "curiosity_answered", ts=ts)
            return {"question": question["id"], "verdict": "answered",
                    "evidence": len(verified),
                    "budget_left": self.budget - self.spent}
        question["attempts"] = question.get("attempts", 0) + 1
        self.store.put(question, "curiosity_insufficient", ts=ts)
        self.store.audit.append("curiosity_insufficient", {
            "id": question["id"], "evidence": len(verified)}, ts=ts)
        return {"question": question["id"], "verdict": "insufficient",
                "evidence": len(verified),
                "budget_left": self.budget - self.spent}

    def record_finding(self, question_id, finding_text, citations,
                       ts=None):
        with self._budget_lock():
            return self._record_finding_locked(
                question_id, finding_text, citations, ts=ts)

    def _record_finding_locked(self, question_id, finding_text,
                               citations, ts=None):
        """Manual finding: refused without verified proof."""
        if not self.enabled:
            raise PatternError("curiosity engine is disabled")
        self._reload()
        question = self.store.get(question_id)
        if question["status"] != "open":
            raise PatternError(f"question {question_id} not open")
        # P0-2: manual findings obey the same sufficiency + budget
        # as investigate_next; one fabricated citation cannot close
        # a question for free.
        if self.spent >= self.budget:
            raise PatternError("curiosity budget exhausted")
        verified = _distinct_citations(verify_citations(
            (citations or [])[:MAX_CITATIONS],
            trusted_registry=self.trusted_registry,
            allow_unpinned_sources=self.allow_unpinned_sources,
            ts=ts))  # raises when uncited/untrusted
        bound = _bound_to_question(question, verified)
        if not bound:
            raise PatternError(
                "finding citations do not name the question key; "
                "unrelated verified citations answer nothing")
        # Sufficiency counts bound evidence only (v0.6.9 lane
        # D): unrelated verified citations cannot pad it.
        if len(bound) < self.sufficiency:
            raise PatternError(
                f"finding needs >= {self.sufficiency} verified "
                f"citations bound to the question key "
                f"(sufficiency), got {len(bound)}")
        # v0.7.0 lane C (P1-8): a structured finding claim
        # (key = value) must pass the same claim binder as
        # memory against its bound citations; free-text
        # findings are labelled unverified, never dressed as
        # bound claims.
        finding_bound = False
        if isinstance(finding_text, str) and re.match(
                r"^\s*[A-Za-z][A-Za-z0-9_.-]*\s*=",
                finding_text):
            try:
                from mothership_organism.memory import \
                    MemoryStore
                MemoryStore._check_claim_binding(
                    finding_text.strip(), bound)
                finding_bound = True
            except Exception as exc:
                raise PatternError(
                    "structured finding_text is not asserted "
                    f"by its bound citations: {exc}") from exc
        self.spent += 1
        self.store.data["budget_spent"] = self.spent
        self.store._save()
        self.store.audit.append("curiosity_spent", {
            "id": question_id, "spent": self.spent,
            "via": "record_finding"}, ts=ts)
        question.update(status="answered", answered_at=now(ts),
                        finding={"text": finding_text,
                                 "text_bound": finding_bound,
                                 "citations": verified,
                                 "budget_spent": self.spent})
        return self.store.put(question, "curiosity_answered", ts=ts)

    def status(self):
        return {"enabled": self.enabled, "budget": self.budget,
                "spent": self.spent,
                "open": len(self.queue()),
                "answered": len([q for q in self.store.all()
                                 if q["status"] == "answered"])}

    def verify_audit(self):
        return self.store.verify_audit()
