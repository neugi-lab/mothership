"""Vault HMAC integrity + key-file mode rules (incl. nt-sim).

Dummy secret only. The human-authority key is a test value in a
temp dir; nothing here touches a real vault.
"""
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from mothership_gateway import settings
from mothership_gateway.settings import SettingsError, Vault
from mothership_trust.authority import mint_human_stamp

DUMMY = "dummy-secret-value-123"


class VaultHmac(unittest.TestCase):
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

    def _put(self, name="demo_key"):
        stamp = mint_human_stamp(
            "vault", target=name,
            payload={"name": name, "action": "put"})
        return self.vault.put(name, DUMMY, provenance=stamp)

    def test_put_names_and_decrypt_roundtrip(self):
        result = self._put()
        self.assertTrue(result["stored"])
        self.assertNotIn(DUMMY, str(result))
        self.assertEqual(self.vault.names(), ["demo_key"])
        item = self.vault._item("demo_key")
        self.assertEqual(self.vault._decrypt("demo_key", item), DUMMY)
        # Ciphertext at rest is not the plaintext.
        raw = (self.home / "vault.json").read_text(encoding="utf-8")
        self.assertNotIn(DUMMY, raw)

    def test_put_without_human_stamp_refused(self):
        with self.assertRaises(SettingsError):
            self.vault.put("demo_key", DUMMY, provenance=None)
        with self.assertRaises(SettingsError):
            self.vault.put("demo_key", DUMMY, provenance="human")

    def test_tampered_cipher_fails_hmac_tag(self):
        self._put()
        item = self.vault._item("demo_key")
        import base64
        cipher = bytearray(base64.b64decode(item["cipher"]))
        cipher[0] ^= 0xFF
        item["cipher"] = base64.b64encode(bytes(cipher)).decode()
        with self.assertRaises(SettingsError) as ctx:
            self.vault._decrypt("demo_key", item)
        self.assertIn("integrity", str(ctx.exception))

    def test_tag_binds_name(self):
        # A v2 entry copied under another name must not verify:
        # the HMAC tag binds the key name.
        self._put()
        item = self.vault._item("demo_key")
        with self.assertRaises(SettingsError):
            self.vault._decrypt("other_key", item)

    @unittest.skipIf(os.name == "nt", "POSIX mode bits only")
    def test_broad_key_mode_refused_posix_but_not_nt_sim(self):
        self._put()
        key_path = self.home / "vault.key"
        os.chmod(key_path, 0o644)
        with self.assertRaises(SettingsError) as ctx:
            self.vault._key()
        self.assertIn("broader than 600", str(ctx.exception))
        # nt-sim: Windows synthesises 0o666 and the ACL is the
        # boundary, so the mode check is skipped there.
        with mock.patch.object(settings.os, "name", "nt"):
            self.assertTrue(self.vault._key())
        os.chmod(key_path, 0o600)
        self.assertTrue(self.vault._key())


if __name__ == "__main__":
    unittest.main()
