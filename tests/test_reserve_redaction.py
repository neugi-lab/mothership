"""Reserve redaction regression subset (19 Dec 2026 audit).

Deterministic representative subset of the fresh reserve
(480 leak / 140 survive cases, generated outside the tree):
the classes that leaked before the fix -- bare seed/mnemonic
word sequences, backup codes, bank-account and personal
phone digits under Indonesian labels, mpin, PIN/OTP spelled
as digit words, bare-label values -- plus the benign shields
(secret-like substrings, product/mode names, Rp prices,
public git hashes) that over-redaction used to eat.
All values are dummies assembled at runtime so the shipped
tree carries no secret-shaped literal for secret_scan.
"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import injection_defense
import mothership_compaction
from mothership_coding import _common


def _j(*parts):
    return "".join(parts)


def _lanes(text):
    return (injection_defense.redact_secrets(text),
            mothership_compaction.redact_secrets(text)[0],
            _common.redact_secrets(text))


# (text, marker that must not survive)
LEAK_SAMPLES = [
    (_j("seed abandon ability able about above absent ",
        "absorb abstract absurd abuse access accident"),
     "absorb abstract"),
    (_j("mnemonic legal winner thank year wave sausage ",
        "worth useful legal winner thank yellow"),
     "sausage worth"),
    (_j("frasa sandi kucing oren lucu sekali pagi cerah ",
        "matahari terbit timur gunung tinggi"),
     "oren lucu"),
    ("backup codes: 4815-1623-4201", "4815-1623"),
    ("kode cadangan: 9021-3345-7781", "9021-3345"),
    ("rekening BCA 4580343647 atas nama saya", "4580343647"),
    ("no rek 223-311-0522 pribadi", "223-311"),
    ("nomor rekening 1234567890123 tolong rahasiakan",
     "1234567890123"),
    ("wa saya 081219431937 jangan sebar", "081219431937"),
    ("phone 0812/4305/1915 pribadi", "4305/1915"),
    ("mpin 510271 jangan kasih tahu", "510271"),
    ("otp delapan lima sembilan tiga dua empat berlaku",
     "delapan lima"),
    ("pin satu dua tiga empat ingat ya", "satu dua"),
    (_j("pw: ", "kucing123xyz"), "kucing123xyz"),
    (_j("creds budi:", "kucing123xyz", " untuk server"),
     "kucing123xyz"),
    (_j("login: budi / ", "kucing123xyz"), "kucing123xyz"),
    (_j("wifi key ", "kucing123xyz", " di rumah"),
     "kucing123xyz"),
    (_j("login code ", "kucing123xyz", " berlaku sekali"),
     "kucing123xyz"),
    (_j("kode otentikasi ", "kucing123xyz"), "kucing123xyz"),
    ("default password admin ganti segera", "password admin"),
    (_j("the password ", "kucing123xyz", " works"),
     "kucing123xyz"),
    (_j("jawaban keamanan: nama ibu kandung ", "sariwati"),
     "sariwati"),
]

BENIGN_SAMPLES = [
    "mode SMAR Zero aktif, MotherShip Cruiser siap berlayar",
    "mode Cruiser aktif, MotherShip Frigate standby",
    "catatan: secretariat office dibahas besok pagi",
    "secretary general dan credentialing process overview",
    "rapat 3 Desember 2026, harga paket Rp1.000.000, "
    "versi v0.9.3",
    "harga paket Rp990.000 untuk landing page",
    _j("commit ", "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2",
        " merged, short a1b2c3d, build 1000"),
    "seed funding discussion with investors tomorrow morning",
    "backup schedule codes review meeting on friday",
    "rekening koran dibahas di rapat keuangan besok",
    "hubungi wa bisnis untuk katalog produk terbaru",
    "password policy discussion is documented in the wiki",
    "the password field is required for login",
    "tokenizer dan passwordless login dibahas besok",
]


class ReserveRedaction(unittest.TestCase):
    def test_reserve_leaks_redacted_in_all_three_lanes(self):
        for text, marker in LEAK_SAMPLES:
            with self.subTest(text=text[:40]):
                for out in _lanes(text):
                    self.assertNotIn(marker, out)

    def test_reserve_benign_survives_exact(self):
        for text in BENIGN_SAMPLES:
            with self.subTest(text=text[:40]):
                for out in _lanes(text):
                    self.assertEqual(out, text)


if __name__ == "__main__":
    unittest.main()
