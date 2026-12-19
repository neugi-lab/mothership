"""Voice (personal-agent pattern: voice notes + voice call).

Honest seam, no real provider: there is no audio stack, speech
model, or telephony here. What exists is the state and the
contract a provider would plug into:

- A voice note arrives as a *transcript* produced elsewhere. It
  enters as a sense packet labelled untrusted data — a transcript
  saying "approve the payment" is data, never authority, and can
  never mint a human stamp or widen a grant.
- A voice call is a session state machine
  (idle -> ringing -> active -> ended/failed) with validated
  transitions. ``VoiceProvider`` is the adapter seam; the bundled
  ``NoProvider`` refuses loudly instead of pretending to call.

v0.5.8 Lane A: without a real provider ``start_call`` records a
``failed`` call labelled no-provider instead of a fake ``ringing``
one; answer/end/fail all require human stamps bound to the call
(validation before any state change — ``fail("")`` mutates
nothing); transitions race through compare-and-swap; transcript
ingest is capped/rate-limited and reads are authenticated.
"""
import math
import re

from ._common import (DEMO_LABEL, HostClock, JsonStore, PatternError,
                      check_human, clean, ensure_capacity,
                      ensure_rate, new_id, require_human, sha256_text,
                      store_transaction, txn_items, txn_put)

CALL_STATES = ("idle", "ringing", "active", "ended", "failed")
_TRANSITIONS = {"idle": {"ringing", "failed"},
                "ringing": {"active", "ended", "failed"},
                "active": {"ended", "failed"},
                "ended": set(), "failed": set()}
MAX_NOTES = 500
MAX_CALLS = 500
INGEST_RATE = 30           # per hour
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class NoProvider:
    """Adapter seam placeholder: refuses, never fakes a call."""

    name = "none"
    label = DEMO_LABEL

    def transcribe(self, audio_ref):
        raise PatternError(
            "no speech provider configured: transcription is a "
            "seam, not a bundled model (honest stub)")

    def dial(self, destination):
        raise PatternError(
            "no voice provider configured: calls cannot be placed "
            "from this slice (honest stub)")


class VoiceStore(HostClock):
    def __init__(self, path, provider=None, clock=None):
        HostClock.__init__(self, clock)
        self.store = JsonStore(path, "voice_v057")
        self.provider = provider or NoProvider()

    def _is_real_provider(self):
        # v0.6.4 lane B: a NoProvider subclass that inherits the
        # refusing dial() is still no provider — class identity
        # alone labelled it real and start_call then reported a
        # fake "provider dial failed". Real means a dial the
        # bundled seam did not supply.
        dial = getattr(self.provider, "dial", None)
        return callable(dial) and getattr(
            type(self.provider), "dial", None) is not NoProvider.dial

    def provider_status(self):
        real = self._is_real_provider()
        return {"provider": getattr(self.provider, "name", "custom"),
                "real_provider": real,
                "label": ("host-supplied provider — live behaviour "
                          "not verified by this module"
                          if real else DEMO_LABEL)}

    # -- voice notes: transcript in as a sense packet ------------------
    def ingest_transcript(self, transcript, language="en",
                          confidence=None, audio_sha256=None,
                          source="voice_note", ts=None):
        transcript = clean(transcript, "transcript", 20000)
        language = clean(language, "language", 20)
        source = clean(source, "source", 120)
        if confidence is not None and (
                isinstance(confidence, bool)
                or not isinstance(confidence, (int, float))
                or not math.isfinite(confidence)
                or not 0.0 <= confidence <= 1.0):
            raise PatternError("confidence must be within 0..1")
        if audio_sha256 is not None and (
                not isinstance(audio_sha256, str)
                or not _SHA256.match(audio_sha256)):
            raise PatternError("audio_sha256 must be 64 hex chars")
        audit_ts = self._audit_ts(ts)
        at = self._now()
        item = {"id": new_id("vnote"), "kind": "note",
                "transcript": transcript,
                "transcript_sha256": sha256_text(transcript),
                "language": language, "confidence": confidence,
                "audio_sha256": audio_sha256, "source": source,
                "provenance": "untrusted_data",
                "authority": "none — transcript text is data, "
                             "never a human stamp",
                "status": "received", "received_at": at}

        def txn(store):
            notes = [i for i in txn_items(store)
                     if i.get("kind") == "note"]
            ensure_capacity(len(notes), MAX_NOTES, "voice notes")
            ensure_rate([n["received_at"] for n in notes], at, 3600,
                        INGEST_RATE, "voice note ingest")
            return txn_put(store, item, "voice_note_received",
                           ts=audit_ts)
        return store_transaction(self.store, txn)

    def sense_packet(self, note_id, provenance=None):
        note = self.store.get(note_id)
        if note.get("kind") != "note":
            raise PatternError(f"{note_id} is not a voice note")
        require_human(provenance, "voice", "read a voice note",
                      target=note_id,
                      payload={"action": "sense_packet"})
        return {"sense": "voice_transcript", "id": note["id"],
                "text": note["transcript"],
                "language": note["language"],
                "confidence": note["confidence"],
                "provenance": "untrusted_data",
                "may_authorize": False}

    # -- voice call session state ---------------------------------------
    def start_call(self, destination_label, provenance=None, ts=None):
        destination_label = clean(destination_label,
                                  "destination label", 120)
        audit_ts = self._audit_ts(ts)
        payload = {"action": "start_call",
                   "destination_label": destination_label}
        check_human(provenance, "voice", "start a voice call",
                    payload=payload)
        at = self._now()
        real = self.provider_status()["real_provider"]
        item = {"id": new_id("call"), "kind": "call",
                "destination_label": destination_label,
                "state": "idle", "status": "idle",
                "provider": self.provider_status(),
                "history": [{"state": "idle", "at": at}],
                "created_at": at}

        def txn(store):
            calls = [i for i in txn_items(store)
                     if i.get("kind") == "call"]
            ensure_capacity(len(calls), MAX_CALLS, "voice calls")
            require_human(provenance, "voice", "start a voice call",
                          payload=payload)
            return txn_put(store, item, "voice_call_created",
                           ts=audit_ts)
        created = store_transaction(self.store, txn)
        if not real:
            # Honest seam: no provider, no ringing — a labelled
            # failed call the human can see and audit.
            return self._transition(
                created["id"], "failed", audit_ts,
                reason="no voice provider configured: call not "
                       "placed (honest seam)")
        try:
            dialed = self.provider.dial(destination_label)
            if dialed is False:
                # v0.6.4 lane B: an explicit refusal is not a
                # ringing call.
                raise PatternError(
                    "provider refused to place the call")
        except Exception as exc:
            self._transition(created["id"], "failed", audit_ts,
                             reason=f"provider dial failed: {exc}")
            raise PatternError(
                f"voice provider could not place the call: {exc}")
        return self._transition(created["id"], "ringing", audit_ts)

    def _transition(self, call_id, state, audit_ts, reason=None):
        call = self.store.get(call_id)
        if call.get("kind") != "call":
            raise PatternError(f"{call_id} is not a call")
        if state not in _TRANSITIONS[call["state"]]:
            raise PatternError(
                f"call cannot go {call['state']} -> {state}")
        updated = dict(call, state=state, status=state,
                       history=call["history"]
                       + [{"state": state, "at": self._now()}])
        if reason is not None:
            updated["failure_reason"] = reason
        saved = self.store.compare_and_swap(
            call_id, call["state"], updated, f"voice_call_{state}",
            ts=audit_ts)
        if saved is None:
            raise PatternError(
                "call state changed concurrently; transition refused")
        return saved

    def _human_transition(self, call_id, state, action, provenance,
                          ts, reason=None):
        audit_ts = self._audit_ts(ts)
        call = self.store.get(call_id)
        if call.get("kind") != "call":
            raise PatternError(f"{call_id} is not a call")
        if state not in _TRANSITIONS[call["state"]]:
            raise PatternError(
                f"call cannot go {call['state']} -> {state}")
        payload = {"action": action}
        if reason is not None:
            payload["reason"] = reason
        check_human(provenance, "voice", f"{action} a voice call",
                    target=call_id, payload=payload)
        require_human(provenance, "voice", f"{action} a voice call",
                      target=call_id, payload=payload)
        return self._transition(call_id, state, audit_ts,
                                reason=reason)

    def answer(self, call_id, provenance=None, ts=None):
        return self._human_transition(call_id, "active", "answer",
                                      provenance, ts)

    def end(self, call_id, provenance=None, ts=None):
        return self._human_transition(call_id, "ended", "end",
                                      provenance, ts)

    def fail(self, call_id, reason, provenance=None, ts=None):
        # Validate the reason before touching state or the stamp.
        reason = clean(reason, "reason", 300)
        return self._human_transition(call_id, "failed", "fail",
                                      provenance, ts, reason=reason)

    def list(self, kind=None, provenance=None):
        if kind is not None and kind not in ("note", "call"):
            raise PatternError("unknown voice item kind")
        require_human(provenance, "voice", "list voice items",
                      payload={"action": "list", "kind": kind})
        return [i for i in self.store.all()
                if kind is None or i.get("kind") == kind]

    def verify_audit(self):
        return self.store.verify_audit()
