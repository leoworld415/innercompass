"""Unit tests for authenticated AES-256-CTR + HMAC-SHA256 backup encryption."""
from __future__ import annotations

import base64
import json
import unittest

import tests.test_env  # noqa: F401
from utils import backup_crypto


class TestBackupCrypto(unittest.TestCase):
    def test_nist_fips_197_appendix_c3_aes256_vector(self) -> None:
        """Verify pure-Python AES-256 block cipher against official NIST FIPS-197 C.3."""
        key = bytes.fromhex(
            "000102030405060708090a0b0c0d0e0f"
            "101112131415161718191a1b1c1d1e1f"
        )
        plaintext = bytes.fromhex("00112233445566778899aabbccddeeff")
        expected = bytes.fromhex("8ea2b7ca516745bfeafc49904b496089")

        round_keys = backup_crypto._expand_key_256(key)
        actual = backup_crypto.aes256_encrypt_block(plaintext, round_keys)
        self.assertEqual(actual, expected)

    def test_encrypt_decrypt_round_trip(self) -> None:
        sample = json.dumps(
            {
                "schema": "innercompass_full_backup_v1",
                "note": "雙相情緒測試備份 12345",
                "items": list(range(100)),
            },
            ensure_ascii=False,
        ).encode("utf-8")

        enc = backup_crypto.encrypt_backup_bytes(sample, "StrongPass!2026")
        self.assertTrue(backup_crypto.is_encrypted_backup(enc))
        self.assertFalse(backup_crypto.is_encrypted_backup(sample))

        dec = backup_crypto.decrypt_backup_bytes(enc, "StrongPass!2026")
        self.assertEqual(dec, sample)

    def test_wrong_password_rejected(self) -> None:
        enc = backup_crypto.encrypt_backup_bytes(b'{"ok": true}', "correct-pass")
        with self.assertRaises(ValueError):
            backup_crypto.decrypt_backup_bytes(enc, "wrong-pass")

    def test_tampered_ciphertext_rejected_by_hmac(self) -> None:
        enc = backup_crypto.encrypt_backup_bytes(b'{"sensitive": "data"}', "my-pass-99")
        obj = json.loads(enc.decode("utf-8"))
        ct = bytearray(base64.b64decode(obj["ct_b64"]))
        ct[0] ^= 0xFF
        obj["ct_b64"] = base64.b64encode(bytes(ct)).decode("ascii")
        tampered = json.dumps(obj).encode("utf-8")

        with self.assertRaises(ValueError):
            backup_crypto.decrypt_backup_bytes(tampered, "my-pass-99")

    def test_short_password_rejected(self) -> None:
        with self.assertRaises(ValueError):
            backup_crypto.encrypt_backup_bytes(b"{}", "123")


if __name__ == "__main__":
    unittest.main()
