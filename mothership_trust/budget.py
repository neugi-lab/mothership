"""Evidence-pinned context budget (v0.5.0 leap 5).

Long contexts rot and cost; naive compaction destroys the very
citations proof-carrying consensus depends on (attribution
laundering: a summary gets cited as if it were the source). The
rule here is asymmetric:

- evidence spans are immutable and hash-pinned — collapse never
  touches them, and the packed context re-verifies every pin;
- working notes (role reasoning, drafts, summaries) may collapse to
  a deterministic stub carrying id + SHA-256 + size + archive
  pointer, so the original stays retrievable byte-for-byte;
- instructions are never collapsed either (steering text must stay
  exact).

Token counts are labelled estimates (chars/4, the usual rough
heuristic) alongside exact character/word counts; savings claims
use the same estimator before and after.
"""
import hashlib
import json
import pathlib

KINDS = ("evidence", "working_note", "instruction")


def estimate_tokens(text):
    """Rough chars/4 estimate — labelled as such wherever reported."""
    return (len(text) + 3) // 4


class BudgetError(ValueError):
    pass


class ContextPacker:
    def __init__(self):
        self.segments = []       # ordered [{id, kind, text, sha256}]
        self.archive = {}        # segment id -> original note text

    def add(self, segment_id, kind, text):
        if kind not in KINDS:
            raise BudgetError(f"kind must be one of {KINDS}")
        # Lane N probe C2: the segment id is printed into the packed
        # context inside the collapse stub, so an id carrying a
        # newline/bracket injects arbitrary lines (a fake DECISION)
        # into the very context the evidence pins protect.
        if not isinstance(segment_id, str) or not segment_id \
                or any(c.isspace() or c in "[]<>" or ord(c) < 32
                       for c in segment_id):
            raise BudgetError(
                "segment id must be a single token without "
                "whitespace, brackets or control characters")
        if not isinstance(text, str):
            raise BudgetError("segment text must be a string")
        if kind in ("evidence", "instruction") and not text.strip():
            # Empty evidence pins nothing yet reported precision 1.0
            # (probe C3); an empty instruction steers nothing.
            raise BudgetError(f"{kind} segment text must not be empty")
        if kind == "evidence" and any(
                line.lstrip().startswith(("[segment ",
                                          "[/segment ",
                                          "[collapsed working note"))
                for line in text.split("\n")):
            # v0.6.9 lane D: evidence packs byte-verbatim inside
            # its frame, so evidence carrying frame-delimiter
            # lines forges packed structure (a fake instruction
            # segment after a fake close). Verbatim or refused:
            # never escaped (that would break the pin), never
            # packed as structure.
            raise BudgetError(
                "evidence text contains packed-context frame "
                "delimiters; refusing to pack forged structure")
        if any(s["id"] == segment_id for s in self.segments):
            raise BudgetError(f"duplicate segment id {segment_id}")
        self.segments.append({
            "id": segment_id, "kind": kind, "text": text,
            "sha256": hashlib.sha256(text.encode()).hexdigest()})
        return segment_id

    def _stub(self, segment):
        return (f"[collapsed working note {segment['id']} "
                f"sha256={segment['sha256'][:16]} "
                f"chars={len(segment['text'])} "
                f"retrieve=archive:{segment['id']}]")

    def pack(self, collapse_notes=True, note_budget_chars=None):
        """Return (packed_text, report).

        With ``note_budget_chars``, notes collapse largest-first
        until the packed size fits or only evidence/instructions
        remain (evidence is never sacrificed to fit a budget; the
        report says so honestly via ``over_budget``).
        """
        notes = [s for s in self.segments if s["kind"] == "working_note"]
        collapsed = set()
        if collapse_notes:
            if note_budget_chars is None:
                collapsed = {s["id"] for s in notes}
            else:
                size = sum(len(s["text"]) for s in self.segments)
                for s in sorted(notes, key=lambda s: -len(s["text"])):
                    if size <= note_budget_chars:
                        break
                    size -= len(s["text"]) - len(self._stub(s))
                    collapsed.add(s["id"])
        parts, evidence_ok = [], 0
        for s in self.segments:
            if s["id"] in collapsed:
                self.archive[s["id"]] = s["text"]
                parts.append(self._stub(s))
            else:
                # D-12: frame every segment with id+kind delimiters
                # and escape stub-shaped lines inside note text, so
                # a working note cannot forge a collapsed-note stub
                # or a DECISION line indistinguishable from real
                # packed structure. Evidence text itself stays
                # byte-verbatim inside its frame.
                text = s["text"]
                if s["kind"] != "evidence":
                    text = "\n".join(
                        (" " + line if line.lstrip().startswith(
                            "[collapsed working note")
                         or line.lstrip().startswith("[segment ")
                         or line.lstrip().startswith("[/segment ")
                         else line)
                        for line in text.split("\n"))
                parts.append(
                    f"[segment {s['id']} kind={s['kind']}]\n"
                    f"{text}\n[/segment {s['id']}]")
                if s["kind"] == "evidence":
                    digest = hashlib.sha256(
                        s["text"].encode()).hexdigest()
                    if digest != s["sha256"]:
                        # Lane N probe C1: evidence mutated after add
                        # used to pack anyway, reporting citation
                        # precision 1.0 against the mutated text.
                        # A broken pin fails closed; it never packs.
                        raise BudgetError(
                            f"evidence segment {s['id']} no longer "
                            "matches its hash pin; refusing to pack "
                            "mutated evidence")
                    evidence_ok += 1
        packed = "\n".join(parts)
        before = "\n".join(s["text"] for s in self.segments)
        evidence_total = sum(1 for s in self.segments
                             if s["kind"] == "evidence")
        # Citation precision: every evidence span verbatim in packed.
        verbatim = sum(1 for s in self.segments
                       if s["kind"] == "evidence" and s["text"] in packed)
        report = {
            "segments": len(self.segments),
            "evidence_segments": evidence_total,
            "notes_collapsed": len(collapsed),
            "chars_before": len(before), "chars_after": len(packed),
            "est_tokens_before": estimate_tokens(before),
            "est_tokens_after": estimate_tokens(packed),
            "est_token_saving_pct": (
                round(100 * (1 - estimate_tokens(packed) /
                             max(1, estimate_tokens(before))), 2)),
            "evidence_pins_verified": evidence_ok,
            # Lane D: zero evidence measures nothing; a vacuous
            # 1.0 read as perfect citations. None = not measured.
            "citation_precision": (verbatim / evidence_total
                                   if evidence_total else None),
            "over_budget": bool(note_budget_chars is not None
                                and len(packed) > note_budget_chars),
            "estimator": "chars/4 (estimate)",
        }
        return packed, report

    def retrieve(self, segment_id):
        """Byte-exact original of a collapsed note."""
        if segment_id not in self.archive:
            raise BudgetError(f"no archived note {segment_id}")
        return self.archive[segment_id]


def packer_from_run(run_dir):
    """Build segments from a real recorded run's artifacts.

    Evidence = accepted blackboard claims with positions (the
    verbatim citations consensus relied on). Working notes = raw
    role responses + plan actions. Nothing is invented; missing
    artifacts simply contribute no segments.
    """
    run = pathlib.Path(run_dir)
    packer = ContextPacker()
    board_path = run / "blackboard.json"
    if board_path.is_file():
        board = json.loads(board_path.read_text(encoding="utf-8"))
        for i, entry in enumerate(board.get("accepted", [])):
            packer.add(f"evidence-{i}", "evidence",
                       f"{entry.get('claim', '')} "
                       f"[{entry.get('position', '')}]")
    for name in ("planner-raw-response.json",
                 "reviewer-raw-response.json",
                 "critic-raw-response.json", "plan.json",
                 "findings.json", "consensus.json"):
        path = run / name
        if path.is_file():
            packer.add(f"note-{name}", "working_note",
                       path.read_text(errors="replace", encoding="utf-8"))
    return packer
