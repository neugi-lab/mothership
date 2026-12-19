"""Vault key DPAPI protection: envelope format, migration, bounds.

Dummy secret only, temp homes only. On non-Windows the DPAPI seam
(``_dpapi_protect``/``_dpapi_unprotect``) is mocked with a fake
reversible transform and ``os.name`` is simulated as ``nt`` the
same way tests/test_vault.py already does; that proves the file
format, migration, and fail-closed logic, NOT real DPAPI. The
real CryptProtectData roundtrip test at the bottom only runs
where os.name == "nt" (Windows CI / physical Windows) and is
skipped elsewhere -- DPAPI is unproven on physical Windows until
that test has run there.
"""
import base64
import os
import pathlib
import stat
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from mothership_gateway import settings
from mothership_gateway.settings import SettingsError, Vault
from mothership_trust.authority import mint_human_stamp

DUMMY = "dummy-secret-value-123"


def _fake_protect(plaintext):
    # Marker + reversal: not identity, so a test can prove the
    # plaintext key is not what lands on disk.
    return b"FAKE-DPAPI\x00" + plaintext[::-1]


def _fake_unprotect(blob):
    if not blob.startswith(b"FAKE-DPAPI\x00"):
        raise SettingsError("DPAPI unprotect failed (fake)")
    return blob[len(b"FAKE-DPAPI\x00"):][::-1]


class _NtOsShim:
    """settings.os with name == "nt", everything else real.

    Patching the real os.name globally (as test_vault.py does for
    a bare _key() call) makes pathlib try to build WindowsPath
    on Linux and explode inside unrelated code; the shim keeps
    the simulation inside the module under test."""

    name = "nt"

    def __getattr__(self, item):
        return getattr(os, item)


def _nt_os():
    return mock.patch.object(settings, "os", _NtOsShim())


class _PosixOsShim:
    """settings.os with name == "posix" (legacy key creation),
    so the legacy-then-upgrade tests also work on real Windows,
    where an unpatched _put() already writes a DPAPI envelope."""
    name = "posix"
    def __getattr__(self, item):
        return getattr(os, item)


def _posix_os():
    return mock.patch.object(settings, "os", _PosixOsShim())


def _nt_sim():
    """Simulate Windows + working DPAPI around a block."""
    return mock.patch.multiple(
        settings,
        _dpapi_protect=_fake_protect,
        _dpapi_unprotect=_fake_unprotect)


class _VaultCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = pathlib.Path(self._tmp.name)
        env = {
            "NEUGI_HUMAN_AUTHORITY_KEY":
                "dummy-test-authority-key-123456",
            "NEUGI_HUMAN_AUTHORITY_SPENT_FILE":
                str(root / "spent.json"),
        }
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.home = root / "home"
        self.vault = Vault(self.home)
        self.key_path = self.home / "vault.key"

    def _stamp(self, name="demo_key"):
        return mint_human_stamp(
            "vault", target=name,
            payload={"name": name, "action": "put"})

    def _put(self, vault=None, name="demo_key"):
        vault = vault or self.vault
        return vault.put(name, DUMMY, provenance=self._stamp(name))


class EnvelopeFormat(unittest.TestCase):
    def test_roundtrip(self):
        blob = b"\x00\x01binary-blob\xff" * 8
        raw = settings._encode_dpapi_envelope(blob)
        self.assertTrue(raw.startswith(b"dpapi1:"))
        self.assertEqual(settings._decode_dpapi_envelope(raw), blob)

    def test_legacy_hex_is_not_an_envelope(self):
        legacy = b"ab" * 32  # token_hex(32) shape
        self.assertIsNone(settings._decode_dpapi_envelope(legacy))

    def test_malformed_envelope_refused_not_legacy(self):
        for raw in (b"dpapi1:not!!base64", b"dpapi1:", b"dpapi1:  "):
            with self.assertRaises(SettingsError):
                settings._decode_dpapi_envelope(raw)

    def test_protection_label_matches_os(self):
        expected = "dpapi-current-user" if os.name == "nt" \
            else "posix-mode-0600"
        self.assertEqual(settings.vault_key_protection(), expected)


class PosixKeyUnchanged(_VaultCase):
    @unittest.skipIf(os.name == "nt", "POSIX behaviour")
    def test_create_stays_legacy_plaintext_0600(self):
        self._put()
        raw = self.key_path.read_bytes().strip()
        # Format unchanged from before DPAPI: bare hex token.
        self.assertIsNone(settings._decode_dpapi_envelope(raw))
        self.assertEqual(len(raw), 64)
        int(raw, 16)  # hex
        mode = stat.S_IMODE(self.key_path.lstat().st_mode)
        self.assertEqual(mode, 0o600)
        item = self.vault._item("demo_key")
        self.assertEqual(
            self.vault._decrypt("demo_key", item), DUMMY)

    @unittest.skipIf(os.name == "nt", "POSIX behaviour")
    def test_dpapi_envelope_refused_off_windows(self):
        # A vault.key copied from Windows must fail labelled,
        # not decrypt to garbage or crash raw.
        self.key_path.write_bytes(
            settings._encode_dpapi_envelope(b"x" * 64) + b"\n")
        os.chmod(self.key_path, 0o600)
        with self.assertRaises(SettingsError) as ctx:
            self.vault._key()
        self.assertIn("DPAPI", str(ctx.exception))
        self.assertIn("Windows", str(ctx.exception))


class WindowsSimulated(_VaultCase):
    """os.name == nt + fake DPAPI seam (format/logic proof)."""

    def test_new_key_written_as_envelope_only(self):
        stamp = self._stamp()
        with _nt_os(), _nt_sim():
            self.vault.put("demo_key", DUMMY, provenance=stamp)
            key = self.vault._key()
            item = self.vault._item("demo_key")
            self.assertEqual(
                self.vault._decrypt("demo_key", item), DUMMY)
        on_disk = self.key_path.read_bytes()
        self.assertTrue(on_disk.startswith(b"dpapi1:"))
        # The plaintext key itself is nowhere in the file.
        self.assertNotIn(key, on_disk)
        self.assertNotIn(
            base64.b64encode(key), on_disk)

    def test_legacy_key_readable_then_upgraded(self):
        # Legacy vault created the old way (plaintext key).
        with _posix_os():
            self._put()
        legacy = self.key_path.read_bytes()
        self.assertIsNone(
            settings._decode_dpapi_envelope(legacy.strip()))
        legacy_key = legacy.strip()
        # First read on Windows: same key back, file upgraded,
        # existing vault.json entries still decrypt.
        with _nt_os(), _nt_sim():
            self.assertEqual(self.vault._key(), legacy_key)
            item = self.vault._item("demo_key")
            self.assertEqual(
                self.vault._decrypt("demo_key", item), DUMMY)
            # Second read goes through the envelope path.
            self.assertEqual(self.vault._key(), legacy_key)
        on_disk = self.key_path.read_bytes()
        self.assertTrue(on_disk.startswith(b"dpapi1:"))
        self.assertNotIn(legacy_key, on_disk)
        audit = (self.home / "vault-audit.jsonl").read_text(encoding="utf-8")
        self.assertIn("vault_key_upgraded", audit)

    def test_create_fails_closed_when_dpapi_unavailable(self):
        def boom(_plaintext):
            raise SettingsError("DPAPI protect failed (fake)")

        stamp = self._stamp()
        with _nt_os(), \
                mock.patch.object(settings, "_dpapi_protect", boom):
            with self.assertRaises(SettingsError):
                self.vault.put("demo_key", DUMMY, provenance=stamp)
        # No plaintext fallback file was written.
        self.assertFalse(self.key_path.exists())

    def test_failed_upgrade_keeps_legacy_readable(self):
        with _posix_os():
            self._put()
        legacy = self.key_path.read_bytes()

        def boom(_plaintext):
            raise SettingsError("DPAPI protect failed (fake)")

        with _nt_os(), \
                mock.patch.object(settings, "_dpapi_protect", boom):
            # Existing vault is not bricked by a DPAPI failure.
            self.assertEqual(self.vault._key(), legacy.strip())
            item = self.vault._item("demo_key")
            self.assertEqual(
                self.vault._decrypt("demo_key", item), DUMMY)
        # File untouched, failure audit-logged, not silent.
        self.assertEqual(self.key_path.read_bytes(), legacy)
        audit = (self.home / "vault-audit.jsonl").read_text(encoding="utf-8")
        self.assertIn("vault_key_upgrade_failed", audit)

    def test_tampered_envelope_refused_labelled(self):
        stamp = self._stamp()
        with _nt_os(), _nt_sim():
            self.vault.put("demo_key", DUMMY, provenance=stamp)
        raw = self.key_path.read_bytes().strip()
        blob = bytearray(settings._decode_dpapi_envelope(raw))
        blob[0] ^= 0xFF  # break the fake marker
        self.key_path.write_bytes(
            settings._encode_dpapi_envelope(bytes(blob)) + b"\n")
        fresh = Vault(self.home)
        with _nt_os(), _nt_sim():
            with self.assertRaises(SettingsError):
                fresh._key()


@unittest.skipUnless(os.name == "nt",
                     "real DPAPI roundtrip needs Windows")
class RealDpapiWindows(_VaultCase):
    """The physical-Windows proof. Skipped on every other OS;
    until this has run green on Windows, DPAPI support is
    implemented-but-unproven and must be labelled that way."""

    def test_real_dpapi_roundtrip_and_migration(self):
        self._put()
        on_disk = self.key_path.read_bytes()
        self.assertTrue(on_disk.startswith(b"dpapi1:"))
        key = self.vault._key()
        self.assertNotIn(key, on_disk)
        item = self.vault._item("demo_key")
        self.assertEqual(
            self.vault._decrypt("demo_key", item), DUMMY)
        # Direct seam roundtrip, binary-safe.
        blob = settings._dpapi_protect(b"probe\x00bytes")
        self.assertEqual(
            settings._dpapi_unprotect(blob), b"probe\x00bytes")


if __name__ == "__main__":
    unittest.main()
