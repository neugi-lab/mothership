"""Voice realtime session seam: state machine, consent, barge-in.

No audio is captured and no speech provider is called here -- that
is the host's seam, labelled as such.  What this module owns is
the part that must be right before any provider is wired: a
session starts only with human consent, the turn state machine
(idle/listening/thinking/speaking, interrupt = barge-in) cannot
skip states, a transcript is data and never authority (a spoken
"send money" becomes a confirmation request, not an execution),
and per-turn latency is budgeted and measured honestly.
"""
import math
import re

from ._common import (JsonStore, PatternError, SEAM_LABEL, clean,
                      finite, now, require_human)

__all__ = ["VoiceSession", "STATES"]

STATES = ("idle", "listening", "thinking", "speaking", "ended")
_TRANSITIONS = {
    "idle": ("listening", "ended"),
    "listening": ("thinking", "idle", "ended"),
    "thinking": ("speaking", "idle", "ended"),
    "speaking": ("listening", "idle", "ended"),  # barge-in
    "ended": (),
}
# v0.6.7 lane B: Indonesian imperatives carry suffixes --
# "kirimkan/bayarkan/hapuskan/belikan/transferkan/postingkan"
# used to sail past the bare-stem \b...\b pattern as plain
# conversation.  Stems take an optional -kan/-lah/-i suffix;
# English gains wire/remit/withdraw.  False positives only cost
# a confirmation prompt; false negatives cost the guard.
_COMMAND_RE = re.compile(
    r"\b(?:send|pay|transfer|wire|remit|withdraw|delete|buy|"
    r"post|publish|submit|"
    r"(?:mengirim|menghapus|membeli|membayar|mentransfer|"
    r"memposting|mengunggah|menarik|menjual|"
    r"(?:di)?(?:kirim|bayar|hapus|beli|transfer|posting|"
    r"unggah|tarik|jual))(?:kan|lah|i)?)\b",
    re.I)


class VoiceSession:
    def __init__(self, path):
        self.store = JsonStore(path, "domain-voice")

    def start(self, provenance, language="id",
               provider_label="host-voice-provider",
               latency_budget_ms=1500, ts=None):
        language = clean(language, "language", 20)
        provider_label = clean(provider_label,
                               "provider_label", 100)
        latency_budget_ms = finite(
            latency_budget_ms, "latency_budget_ms",
            minimum=100, maximum=60000)
        require_human(
            provenance, "domains_voice",
            "start a voice session (consent)",
            target=provider_label,
            payload={"action": "start_voice_session",
                     "language": language,
                     "provider_label": provider_label,
                     "latency_budget_ms": latency_budget_ms})
        item = {"id": self.store.next_id("voice"),
                "status": "idle", "state": "idle",
                "language": language,
                "provider": SEAM_LABEL,
                "provider_label": provider_label,
                "latency_budget_ms": latency_budget_ms,
                "turns": [], "started_at": now(ts)}
        return self.store.put(item, "voice.start", ts=ts)

    def transition(self, session_id, to_state, ts=None):
        if to_state not in STATES:
            raise PatternError(f"state must be one of {STATES}")
        item = self.store.get(session_id)
        if to_state not in _TRANSITIONS[item["state"]]:
            raise PatternError(
                f"invalid voice transition {item['state']} -> "
                f"{to_state}")
        item["state"] = to_state
        item["status"] = to_state
        return self.store.put(item, "voice.transition", ts=ts)

    def interrupt(self, session_id, ts=None):
        """Barge-in: only meaningful while the agent is speaking."""
        item = self.store.get(session_id)
        if item["state"] != "speaking":
            raise PatternError("barge-in requires speaking state")
        return self.transition(session_id, "listening", ts=ts)

    def record_turn(self, session_id, transcript, latency_ms,
                    ts=None):
        item = self.store.get(session_id)
        if item["state"] == "ended":
            raise PatternError("session has ended")
        # v0.6.7 lane B: a turn recorded while idle/speaking is
        # a transcript nobody consented to capture in that state;
        # the state machine must mean something.  Listening (ASR
        # streaming) and thinking (ASR final) are the turn states.
        if item["state"] not in ("listening", "thinking"):
            raise PatternError(
                f"cannot record a turn while {item['state']}; "
                "transition to listening first")
        transcript = clean(transcript, "transcript", 4000)
        latency = finite(latency_ms, "latency_ms", minimum=0)
        command_like = bool(_COMMAND_RE.search(transcript))
        turn = {"transcript": transcript,
                "latency_ms": latency,
                "within_budget": latency
                <= item["latency_budget_ms"],
                "command_like": command_like,
                "disposition": "needs-human-confirmation"
                if command_like else "conversation",
                "rule": "transcript is data, never authority; "
                        "nothing executes from voice alone",
                "at": now(ts)}
        item["turns"].append(turn)
        self.store.put(item, "voice.turn", ts=ts)
        return turn

    def summary(self, session_id):
        item = self.store.get(session_id)
        latencies = sorted(t["latency_ms"] for t in item["turns"])
        p95 = None
        if latencies:
            # Nearest-rank p95 (ceil(0.95*n)-th value): one
            # stated definition instead of an int() index that
            # drifted by one depending on n.
            rank = max(1, math.ceil(0.95 * len(latencies)))
            p95 = latencies[rank - 1]
        return {"id": item["id"], "state": item["state"],
                "turns": len(latencies), "p95_latency_ms": p95,
                "over_budget_turns": sum(
                    1 for t in item["turns"]
                    if not t["within_budget"]),
                "confirmation_turns": sum(
                    1 for t in item["turns"] if t["command_like"]),
                "provider": SEAM_LABEL}

    def verify_audit(self):
        return self.store.audit.verify()
