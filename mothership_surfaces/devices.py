"""Paired devices (personal-agent pattern: paired-device registry).

Registry + permission layer only: pairing records a device and
the exact capabilities a human granted it (default-deny, scoped,
expiring, revocable). No transport reaches a real device from
this slice — ``authorize`` answers the permission question a
transport would ask, and a device can never grant itself more.

v0.5.8 Lane A: pairing issues a per-device secret (only its hash
is stored; the secret is returned once to the human who paired).
``authorize``/``heartbeat`` must prove that secret — knowing or
guessing a device id grants nothing. Expiry is judged by the host
clock, is mandatory (default + maximum), and heartbeat refuses an
expired grant. Ids are unguessable.
"""
from ._common import (HostClock, JsonStore, PatternError, check_human,
                      clean, ensure_capacity, hash_secret, new_id,
                      new_secret, require_human, secret_matches,
                      store_transaction, txn_items, txn_put,
                      validate_expires_at)

CAPABILITIES = ("read_contacts", "read_calendar", "read_location",
                "send_message", "run_command", "read_health")
DEFAULT_PAIR_TTL = 30 * 86400
MAX_PAIR_TTL = 90 * 86400
MAX_DEVICES = 100


class DeviceRegistry(HostClock):
    def __init__(self, path, clock=None):
        HostClock.__init__(self, clock)
        self.store = JsonStore(path, "device_v057")

    @staticmethod
    def _public(device):
        return {k: v for k, v in device.items()
                if k != "secret_sha256"}

    def pair(self, name, kind, capabilities, expires_at=None,
             provenance=None, ts=None):
        name = clean(name, "device name", 120)
        kind = clean(kind, "device kind", 60)
        if not isinstance(capabilities, (list, tuple, set)) \
                or not all(isinstance(c, str) for c in capabilities):
            raise PatternError("capabilities must be a list of names")
        caps = sorted(set(capabilities))
        unknown = [c for c in caps if c not in CAPABILITIES]
        if unknown or not caps:
            raise PatternError(
                f"capabilities must be a non-empty subset of "
                f"{CAPABILITIES}; unknown: {unknown}")
        audit_ts = self._audit_ts(ts)
        expiry, explicit = validate_expires_at(
            expires_at, self._now(), DEFAULT_PAIR_TTL, MAX_PAIR_TTL)
        payload = {"action": "pair", "name": name, "kind": kind,
                   "capabilities": caps, "expires_at": explicit}
        check_human(provenance, "devices", "pair a device",
                    payload=payload)
        secret = new_secret()
        item = {"id": new_id("dev"), "name": name, "kind": kind,
                "capabilities": caps, "status": "paired",
                "paired_at": self._now(), "expires_at": expiry,
                "last_seen_at": None,
                "secret_sha256": hash_secret(secret),
                "transport": "none — registry only, no device is "
                             "reachable from here"}

        def txn(store):
            ensure_capacity(len(txn_items(store)), MAX_DEVICES,
                            "paired devices")
            require_human(provenance, "devices", "pair a device",
                          payload=payload)
            saved = txn_put(store, item, "device_paired", ts=audit_ts)
            # Secret returned once, to the pairing human; the
            # stored row carries only its hash.
            return dict(self._public(saved), device_secret=secret)
        return store_transaction(self.store, txn)

    def _authenticated(self, device, device_secret):
        return secret_matches(device_secret,
                              device.get("secret_sha256"))

    def _expired(self, device):
        expiry = device.get("expires_at")
        return not isinstance(expiry, (int, float)) \
            or isinstance(expiry, bool) or self._now() > expiry

    def authorize(self, device_id, capability, device_secret=None,
                  ts=None):
        """Default-deny permission answer for a transport seam.

        The device must prove its pairing secret; expiry is the
        host clock's call, never the caller's ``ts``.
        """
        self._audit_ts(ts)
        try:
            device = self.store.get(device_id)
        except PatternError:
            return {"decision": "deny", "reason": "unknown device"}
        if not self._authenticated(device, device_secret):
            return {"decision": "deny",
                    "reason": "device not authenticated"}
        if device["status"] != "paired":
            return {"decision": "deny", "reason": "device unpaired"}
        if self._expired(device):
            return {"decision": "deny", "reason": "grant expired"}
        if capability not in device["capabilities"]:
            return {"decision": "deny",
                    "reason": f"{capability} was not granted"}
        return {"decision": "allow", "device": device["name"],
                "capability": capability}

    def heartbeat(self, device_id, device_secret=None, ts=None):
        audit_ts = self._audit_ts(ts)
        device = self.store.get(device_id)
        if not self._authenticated(device, device_secret):
            raise PatternError("device not authenticated")
        if device["status"] != "paired":
            raise PatternError("unpaired device cannot heartbeat")
        if self._expired(device):
            raise PatternError(
                "expired device cannot heartbeat; re-pair required")
        updated = dict(device, last_seen_at=self._now())
        saved = self.store.compare_and_swap(
            device_id, "paired", updated, "device_seen", ts=audit_ts)
        if saved is None:
            raise PatternError("device state changed; heartbeat refused")
        return self._public(saved)

    def unpair(self, device_id, provenance=None, ts=None):
        audit_ts = self._audit_ts(ts)
        device = self.store.get(device_id)
        if device["status"] != "paired":
            raise PatternError("device is not paired")
        payload = {"action": "unpair"}
        check_human(provenance, "devices", "unpair a device",
                    target=device_id, payload=payload)
        require_human(provenance, "devices", "unpair a device",
                      target=device_id, payload=payload)
        updated = dict(device, status="unpaired", capabilities=[],
                       secret_sha256=None)
        saved = self.store.compare_and_swap(
            device_id, "paired", updated, "device_unpaired",
            ts=audit_ts)
        if saved is None:
            raise PatternError("device state changed; unpair refused")
        return self._public(saved)

    def list(self, provenance=None):
        require_human(provenance, "devices", "list devices",
                      payload={"action": "list"})
        return [self._public(d) for d in self.store.all()]

    def verify_audit(self):
        return self.store.verify_audit()
