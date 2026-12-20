"""Tap-to-decide option cards + reactions (personal-agent patterns).

Option cards compose the v0.5.0 DecisionStore (answer recorded
once, expiry, human stamp) and add plain-language option
descriptions so a lay user taps a button, never types a command.
Reactions are lightweight human signals on any target id
(feed unit, idea, message): one reaction per person per target,
tap again to remove, counts are derived — a reaction is a signal,
never an approval and never proof.

v0.5.8 Lane A: a tap stamp is bound to the card and the exact
choice, ``answered_by`` comes from the stamp actor (a claimed
name that disagrees is refused), expiry is host-clock judged
(a backdated ``ts`` cannot answer an expired card), and the
decision+meta pair is serialised under one directory lock with
meta checked *before* the decision is answered and reconciled
afterwards — a tap can no longer half-land across the two stores
or win twice in a race. Presenting is capped; expiry has a
mandatory default and maximum.
"""
import contextlib
from mothership_portable_lock import (
    O_NOFOLLOW, fchmod_if_available, flock_exclusive)
import pathlib

from mothership_trust.decisions import DecisionStore

from ._common import (HostClock, JsonStore, PatternError, check_human,
                      clean, ensure_capacity, ensure_rate,
                      require_human,
                      store_transaction, txn_items, txn_put,
                      validate_expires_at)

REACTIONS = ("like", "love", "useful", "not_for_me", "save")
DEFAULT_CARD_TTL = 86400
MAX_CARD_TTL = 30 * 86400
MAX_OPEN_CARDS = 20
PRESENT_RATE = 20          # per hour (C-28: present is unauthenticated,
                           # so its cap/rate are the spam bound)
MAX_CARDS = 500
MAX_REACTION_TARGETS = 1000


class OptionCards(HostClock):
    def __init__(self, directory, clock=None):
        HostClock.__init__(self, clock)
        root = pathlib.Path(directory)
        root.mkdir(parents=True, exist_ok=True)
        self.root = root
        self.decisions = DecisionStore(root / "option-cards.json")
        self.meta = JsonStore(root / "option-cards-meta.json",
                              "option_card_v057")

    @contextlib.contextmanager
    def _pair_lock(self):
        """Serialise decision+meta as one unit across threads and
        processes sharing this directory."""
        with open(self.root / ".option-cards.lock", "a+",
            encoding="utf-8", newline="\n") as lock:
            flock_exclusive(lock)
            yield

    def present(self, question, options, expires_at=None, ts=None):
        """options: [(label, plain-language description), ...]"""
        question = clean(question, "question", 500)
        labels, described = [], []
        for option in options or []:
            if isinstance(option, (list, tuple)) and len(option) == 2:
                label, desc = option
            else:
                label, desc = option, ""
            if not isinstance(desc, str):
                raise PatternError("option description must be text")
            labels.append(clean(label, "option label", 120))
            described.append({"label": labels[-1],
                              "description": desc.strip()[:300]})
        if len(labels) < 2 or len(set(labels)) != len(labels):
            raise PatternError("need >=2 distinct non-empty options")
        audit_ts = self._audit_ts(ts)
        expiry, _explicit = validate_expires_at(
            expires_at, self._now(), DEFAULT_CARD_TTL, MAX_CARD_TTL)
        with self._pair_lock():
            all_cards = self.decisions.store.all()
            ensure_capacity(len(all_cards), MAX_CARDS, "option cards")
            open_cards = [c for c in all_cards
                          if c["status"] == "open"
                          and isinstance(c.get("expires_at"),
                                         (int, float))
                          and c["expires_at"] > self._now()]
            ensure_capacity(len(open_cards), MAX_OPEN_CARDS,
                            "open option cards")
            ensure_rate(
                [c.get("presented_at") or 0
                 for c in all_cards], self._now(), 3600,
                PRESENT_RATE, "option card presenting")
            card = self.decisions.present(
                question, labels, expires_at=expiry, ts=self._now())
            self.meta.put({"id": card["id"], "options": described,
                           "status": "open",
                           "presented_at": self._now()},
                          "option_card_presented", ts=audit_ts)
            return dict(card, options=described)

    def _reconcile_meta(self, decision, audit_ts):
        """Meta mirrors the decision; repair a half-landed tap."""
        try:
            meta = self.meta.get(decision["id"])
        except PatternError:
            meta = {"id": decision["id"],
                    "options": [{"label": o, "description": ""}
                                for o in decision["options"]],
                    "status": "open",
                    "presented_at": decision["presented_at"]}
            self.meta.put(meta, "option_card_meta_reconciled",
                          ts=audit_ts)
        if decision["status"] == "answered" \
                and meta["status"] != "answered":
            meta.update(status="answered",
                        choice=decision.get("choice"))
            self.meta.put(meta, "option_card_tapped", ts=audit_ts)
        return meta

    def tap(self, card_id, label, answered_by=None, provenance=None,
            ts=None):
        label = clean(label, "choice", 120)
        audit_ts = self._audit_ts(ts)
        payload = {"action": "tap", "choice": label}
        # Validation first (stamp unburned on refusal): bound stamp,
        # actor identity, card open, unexpired on the host clock,
        # choice offered, meta present.
        actor = check_human(provenance, "decisions", "tap a card",
                            target=card_id, payload=payload)
        if answered_by is not None and answered_by != actor:
            raise PatternError(
                "answered_by must be the stamp actor; claimed "
                "identity is not authority")
        with self._pair_lock():
            decision = self.decisions.store.get(card_id)
            meta = self._reconcile_meta(decision, audit_ts)
            if decision["status"] != "open":
                raise PatternError(
                    f"card {card_id} is {decision['status']} "
                    "(answer recorded once)")
            expiry = decision.get("expires_at")
            if not isinstance(expiry, (int, float)) \
                    or isinstance(expiry, bool) \
                    or self._now() > expiry:
                raise PatternError(f"card {card_id} expired unanswered")
            if label not in decision["options"]:
                raise PatternError(
                    f"choice {label!r} is not an offered option")
            if meta["status"] != "open":
                raise PatternError(f"card {card_id} meta is closed")
            # DecisionStore re-verifies + consumes the stamp; pass
            # the host time so its expiry check cannot be backdated.
            answered = self.decisions.answer(
                card_id, label, actor, ts=self._now(),
                provenance=provenance)
            meta.update(status="answered", choice=label)
            self.meta.put(meta, "option_card_tapped", ts=audit_ts)
            return answered

    def open_cards(self, provenance=None, ts=None):
        audit_ts = self._audit_ts(ts)
        require_human(provenance, "decisions", "list open cards",
                      payload={"action": "list_open"})
        out = []
        with self._pair_lock():
            for card in self.decisions.store.all():
                meta = self._reconcile_meta(card, audit_ts)
                expiry = card.get("expires_at")
                if card["status"] != "open" \
                        or not isinstance(expiry, (int, float)) \
                        or expiry <= self._now():
                    continue
                out.append(dict(card, options=meta["options"]))
        return out

    def verify_audit(self):
        return self.decisions.verify_audit() and self.meta.verify_audit()


class ReactionStore(HostClock):
    def __init__(self, path, clock=None):
        HostClock.__init__(self, clock)
        self.store = JsonStore(path, "reaction_v057")

    def react(self, target_id, reaction, provenance=None, ts=None):
        if reaction not in REACTIONS:
            raise PatternError(f"reaction must be one of {REACTIONS}")
        target_id = clean(target_id, "target id", 200)
        audit_ts = self._audit_ts(ts)
        payload = {"action": "react", "reaction": reaction}
        actor = check_human(provenance, "reactions", "react",
                            target=target_id, payload=payload)
        item_id = f"rxn:{target_id}"

        def txn(store):
            items = txn_items(store)
            item = next((i for i in items if i["id"] == item_id),
                        None)
            if item is None:
                ensure_capacity(len(items), MAX_REACTION_TARGETS,
                                "reaction targets")
                item = {"id": item_id, "target_id": target_id,
                        "status": "active", "reactions": {}}
            require_human(provenance, "reactions", "react",
                          target=target_id, payload=payload)
            if item["reactions"].get(actor) == reaction:
                del item["reactions"][actor]  # tap again removes
                event = "reaction_removed"
            else:
                item["reactions"][actor] = reaction
                event = "reaction_set"
            txn_put(store, item, event, ts=audit_ts)
            return self._counts_of(item, actor)
        return store_transaction(self.store, txn)

    @staticmethod
    def _counts_of(item, actor):
        counts = {}
        for reaction in item["reactions"].values():
            counts[reaction] = counts.get(reaction, 0) + 1
        return {"target_id": item["target_id"], "counts": counts,
                "mine": item["reactions"].get(actor)}

    def counts(self, target_id, provenance=None):
        target_id = clean(target_id, "target id", 200)
        actor = require_human(
            provenance, "reactions", "read reaction counts",
            target=target_id, payload={"action": "counts"})
        try:
            item = self.store.get(f"rxn:{target_id}")
        except PatternError:
            return {"target_id": target_id, "counts": {},
                    "mine": None}
        return self._counts_of(item, actor)

    def verify_audit(self):
        return self.store.verify_audit()
