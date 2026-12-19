"""Deep-research agent: plan, pinned sources, cited synthesis.

Fetching is a seam (the host's gated search/browser connectors do
it).  What this module owns is the evidence discipline generic
"deep research" products usually skip: a source is pinned by hash
when it enters, a claim may cite only a pinned source whose hash
still matches, and the synthesis contains verified claims plus an
explicit gap list -- never fluent uncited filler.
"""
from ._common import (JsonStore, PatternError, SEAM_LABEL, clean,
                      claim_binding, finite, now, sha256_text,
                      verify_citations)

__all__ = ["ResearchAgent"]


class ResearchAgent:
    def __init__(self, path, trusted_registry=None,
                 allow_unpinned_sources=False):
        self.store = JsonStore(path, "domain-research")
        self.trusted_registry = trusted_registry
        self.allow_unpinned = allow_unpinned_sources

    def start(self, question, subquestions, budget_sources=20,
              ts=None):
        question = clean(question, "question")
        if not isinstance(subquestions, list) or not subquestions:
            raise PatternError("at least one subquestion is required")
        subs = [clean(s, "subquestion") for s in subquestions]
        if len(set(subs)) != len(subs):
            raise PatternError("subquestions must be unique")
        budget = int(finite(budget_sources, "budget_sources",
                            minimum=1, maximum=500))
        item = {"id": self.store.next_id("research"),
                "status": "collecting", "question": question,
                "subquestions": subs, "budget_sources": budget,
                "sources": {}, "claims": [],
                "fetch": SEAM_LABEL, "created_at": now(ts)}
        return self.store.put(item, "research.start", ts=ts)

    def add_source(self, research_id, source_ref, source_text,
                   retrieved_via="host-connector", ts=None):
        item = self.store.get(research_id)
        if item["status"] != "collecting":
            raise PatternError("research is not collecting sources")
        source_ref = clean(source_ref, "source_ref", 500)
        if not isinstance(source_text, str) \
                or len(source_text.strip()) < 8:
            raise PatternError("source_text is required")
        if len(source_text) > 2_000_000:
            raise PatternError("source exceeds 2 MB cap")
        digest = sha256_text(source_text)
        existing = item["sources"].get(source_ref)
        if existing and existing["source_sha256"] != digest:
            raise PatternError(
                "source_ref already pinned to different content; "
                "a changed source needs a new ref, not a silent swap")
        if not existing and \
                len(item["sources"]) >= item["budget_sources"]:
            raise PatternError("source budget exhausted")
        # Only the pin is stored, never a second copy of the text.
        item["sources"][source_ref] = {
            "source_sha256": digest, "chars": len(source_text),
            "retrieved_via": clean(retrieved_via, "retrieved_via",
                                   200),
            "pinned_at": now(ts)}
        return self.store.put(item, "research.source", ts=ts)

    def add_claim(self, research_id, text, citations,
                  subquestion_index=None, ts=None):
        item = self.store.get(research_id)
        text = clean(text, "claim text")
        if subquestion_index is not None and not (
                isinstance(subquestion_index, int)
                and 0 <= subquestion_index
                < len(item["subquestions"])):
            raise PatternError("subquestion_index out of range")
        pinned = verify_citations(
            citations, required=True,
            trusted_registry=self.trusted_registry,
            allow_unpinned_sources=self.allow_unpinned, ts=ts)
        for cite in pinned:
            source = item["sources"].get(cite["source_ref"])
            if source is None:
                raise PatternError(
                    "claim cites a source that was never pinned "
                    f"into this research: {cite['source_ref']}")
            if source["source_sha256"] != cite["source_sha256"]:
                raise PatternError(
                    "citation source hash does not match the pin; "
                    "the source changed after pinning")
        bound, binding = claim_binding(
            text, [c.get("quote", "") for c in pinned])
        claim = {"text": text,
                 "status": "verified" if bound else "cited",
                 "binding": binding,
                 "citations": pinned,
                 "subquestion_index": subquestion_index,
                 "added_at": now(ts)}
        item["claims"].append(claim)
        self.store.put(item, "research.claim", ts=ts)
        return claim

    def synthesis(self, research_id, ts=None):
        item = self.store.get(research_id)
        answered = {c["subquestion_index"] for c in item["claims"]
                    if c["subquestion_index"] is not None
                    and c.get("status") == "verified"}
        gaps = [s for i, s in enumerate(item["subquestions"])
                if i not in answered]
        return {"id": item["id"], "question": item["question"],
                "status": "complete" if not gaps else "partial",
                "claims": item["claims"], "gaps": gaps,
                "sources_pinned": len(item["sources"]),
                "fetch": SEAM_LABEL,
                "rule": "synthesis is complete only on verified "
                        "(semantically bound) claims; cited-only "
                        "claims stay gaps; "
                        "unanswered subquestions stay gaps"}

    def verify_audit(self):
        return self.store.audit.verify()
