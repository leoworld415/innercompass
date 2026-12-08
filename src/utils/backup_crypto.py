"""Authenticated AES-256 backup encryption (pure Python, zero native deps).

Construction (Encrypt-then-MAC):
* **KDF**: PBKDF2-HMAC-SHA256 (200,000 iterations, 16-byte random salt) -> 64 bytes:
  - ``K_enc = dk[:32]`` (256-bit AES key)
  - ``K_mac = dk[32:]`` (256-bit HMAC-SHA256 key)
* **Cipher**: NIST FIPS-197 AES-256 in CTR mode with 16-byte random IV/nonce.
* **MAC**: HMAC-SHA256 over ``domain || salt || iv || ciphertext``, verified in
  constant time (``hmac.compare_digest``) BEFORE decryption.
* **Format**: Self-describing UTF-8 JSON envelope (``schema == "innercompass_encrypted_backup_v1"``),
  so encrypted files work identically across Android, Windows, macOS, and Linux,
  and pass cleanly through Android Downloads / Google Drive / DriveSync.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import zlib

ENCRYPTED_SCHEMA = "innercompass_encrypted_backup_v1"
KDF_ITERATIONS = 200_000
_MAC_DOMAIN = b"InnerCompass-Backup-v1-AES256-CTR-HMAC-SHA256"

# --- NIST FIPS-197 AES-256 S-box & Rcon ---------------------------------
_SBOX = (
    0x63, 0x7C, 0x77, 0x7B, 0xF2, 0x6B, 0x6F, 0xC5, 0x30, 0x01, 0x67, 0x2B, 0xFE, 0xD7, 0xAB, 0x76,
    0xCA, 0x82, 0xC9, 0x7D, 0xFA, 0x59, 0x47, 0xF0, 0xAD, 0xD4, 0xA2, 0xAF, 0x9C, 0xA4, 0x72, 0xC0,
    0xB7, 0xFD, 0x93, 0x26, 0x36, 0x3F, 0xF7, 0xCC, 0x34, 0xA5, 0xE5, 0xF1, 0x71, 0xD8, 0x31, 0x15,
    0x04, 0xC7, 0x23, 0xC3, 0x18, 0x96, 0x05, 0x9A, 0x07, 0x12, 0x80, 0xE2, 0xEB, 0x27, 0xB2, 0x75,
    0x09, 0x83, 0x2C, 0x1A, 0x1B, 0x6E, 0x5A, 0xA0, 0x52, 0x3B, 0xD6, 0xB3, 0x29, 0xE3, 0x2F, 0x84,
    0x53, 0xD1, 0x00, 0xED, 0x20, 0xFC, 0xB1, 0x5B, 0x6A, 0xCB, 0xBE, 0x39, 0x4A, 0x4C, 0x58, 0xCF,
    0xD0, 0xEF, 0xAA, 0xFB, 0x43, 0x4D, 0x33, 0x85, 0x45, 0xF9, 0x02, 0x7F, 0x50, 0x3C, 0x9F, 0xA8,
    0x51, 0xA3, 0x40, 0x8F, 0x92, 0x9D, 0x38, 0xF5, 0xBC, 0xB6, 0xDA, 0x21, 0x10, 0xFF, 0xF3, 0xD2,
    0xCD, 0x0C, 0x13, 0xEC, 0x5F, 0x97, 0x44, 0x17, 0xC4, 0xA7, 0x7E, 0x3D, 0x64, 0x5D, 0x19, 0x73,
    0x60, 0x81, 0x4F, 0xDC, 0x22, 0x2A, 0x90, 0x88, 0x46, 0xEE, 0xB8, 0x14, 0xDE, 0x5E, 0x0B, 0xDB,
    0xE0, 0x32, 0x3A, 0x0A, 0x49, 0x06, 0x24, 0x5C, 0xC2, 0xD3, 0xAC, 0x62, 0x91, 0x95, 0xE4, 0x79,
    0xE7, 0xC8, 0x37, 0x6D, 0x8D, 0xD5, 0x4E, 0xA9, 0x6C, 0x56, 0xF4, 0xEA, 0x65, 0x7A, 0xAE, 0x08,
    0xBA, 0x78, 0x25, 0x2E, 0x1C, 0xA6, 0xB4, 0xC6, 0xE8, 0xDD, 0x74, 0x1F, 0x4B, 0xBD, 0x8B, 0x8A,
    0x70, 0x3E, 0xB5, 0x66, 0x48, 0x03, 0xF6, 0x0E, 0x61, 0x35, 0x57, 0xB9, 0x86, 0xC1, 0x1D, 0x9E,
    0xE1, 0xF8, 0x98, 0x11, 0x69, 0xD9, 0x8E, 0x94, 0x9B, 0x1E, 0x87, 0xE9, 0xCE, 0x55, 0x28, 0xDF,
    0x8C, 0xA1, 0x89, 0x0D, 0xBF, 0xE6, 0x42, 0x68, 0x41, 0x99, 0x2D, 0x0F, 0xB0, 0x54, 0xBB, 0x16,
)
_RCON = (0x00, 0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36)
_XTIME = tuple(((i << 1) ^ 0x1B) & 0xFF if (i & 0x80) else (i << 1) for i in range(256))


def _expand_key_256(key: bytes) -> list[list[int]]:
    """Expand a 32-byte AES-256 key into 15 round keys (16 bytes each)."""
    if len(key) != 32:
        raise ValueError("AES-256 requires a 32-byte key")
    words = [list(key[i : i + 4]) for i in range(0, 32, 4)]
    for i in range(8, 60):
        temp = list(words[i - 1])
        if i % 8 == 0:
            temp = [_SBOX[temp[1]] ^ _RCON[i // 8], _SBOX[temp[2]], _SBOX[temp[3]], _SBOX[temp[0]]]
        elif i % 8 == 4:
            temp = [_SBOX[b] for b in temp]
        prev = words[i - 8]
        words.append([prev[j] ^ temp[j] for j in range(4)])
    return [
        words[r * 4] + words[r * 4 + 1] + words[r * 4 + 2] + words[r * 4 + 3]
        for r in range(15)
    ]


def aes256_encrypt_block(block: bytes, round_keys: list[list[int]]) -> bytes:
    """Encrypt a single 16-byte block with AES-256 (NIST FIPS-197)."""
    sbox = _SBOX
    xt = _XTIME
    rk0 = round_keys[0]
    s = [block[i] ^ rk0[i] for i in range(16)]

    for r in range(1, 14):
        # SubBytes + ShiftRows combined
        t0, t1, t2, t3 = sbox[s[0]], sbox[s[5]], sbox[s[10]], sbox[s[15]]
        t4, t5, t6, t7 = sbox[s[4]], sbox[s[9]], sbox[s[14]], sbox[s[3]]
        t8, t9, t10, t11 = sbox[s[8]], sbox[s[13]], sbox[s[2]], sbox[s[7]]
        t12, t13, t14, t15 = sbox[s[12]], sbox[s[1]], sbox[s[6]], sbox[s[11]]

        # MixColumns + AddRoundKey
        rk = round_keys[r]
        u = t0 ^ t1 ^ t2 ^ t3
        s[0] = t0 ^ u ^ xt[t0 ^ t1] ^ rk[0]
        s[1] = t1 ^ u ^ xt[t1 ^ t2] ^ rk[1]
        s[2] = t2 ^ u ^ xt[t2 ^ t3] ^ rk[2]
        s[3] = t3 ^ u ^ xt[t3 ^ t0] ^ rk[3]

        u = t4 ^ t5 ^ t6 ^ t7
        s[4] = t4 ^ u ^ xt[t4 ^ t5] ^ rk[4]
        s[5] = t5 ^ u ^ xt[t5 ^ t6] ^ rk[5]
        s[6] = t6 ^ u ^ xt[t6 ^ t7] ^ rk[6]
        s[7] = t7 ^ u ^ xt[t7 ^ t4] ^ rk[7]

        u = t8 ^ t9 ^ t10 ^ t11
        s[8] = t8 ^ u ^ xt[t8 ^ t9] ^ rk[8]
        s[9] = t9 ^ u ^ xt[t9 ^ t10] ^ rk[9]
        s[10] = t10 ^ u ^ xt[t10 ^ t11] ^ rk[10]
        s[11] = t11 ^ u ^ xt[t11 ^ t8] ^ rk[11]

        u = t12 ^ t13 ^ t14 ^ t15
        s[12] = t12 ^ u ^ xt[t12 ^ t13] ^ rk[12]
        s[13] = t13 ^ u ^ xt[t13 ^ t14] ^ rk[13]
        s[14] = t14 ^ u ^ xt[t14 ^ t15] ^ rk[14]
        s[15] = t15 ^ u ^ xt[t15 ^ t12] ^ rk[15]

    # Final round (no MixColumns)
    rk14 = round_keys[14]
    return bytes((
        sbox[s[0]] ^ rk14[0], sbox[s[5]] ^ rk14[1], sbox[s[10]] ^ rk14[2], sbox[s[15]] ^ rk14[3],
        sbox[s[4]] ^ rk14[4], sbox[s[9]] ^ rk14[5], sbox[s[14]] ^ rk14[6], sbox[s[3]] ^ rk14[7],
        sbox[s[8]] ^ rk14[8], sbox[s[13]] ^ rk14[9], sbox[s[2]] ^ rk14[10], sbox[s[7]] ^ rk14[11],
        sbox[s[12]] ^ rk14[12], sbox[s[1]] ^ rk14[13], sbox[s[6]] ^ rk14[14], sbox[s[11]] ^ rk14[15],
    ))


def _aes256_ctr_xor(data: bytes, key: bytes, iv: bytes) -> bytes:
    """Encrypt or decrypt ``data`` using AES-256-CTR (128-bit big-endian counter)."""
    if len(iv) != 16:
        raise ValueError("CTR IV must be 16 bytes")
    rks = _expand_key_256(key)
    counter = int.from_bytes(iv, "big")
    mask_128 = (1 << 128) - 1
    out = bytearray(len(data))
    for off in range(0, len(data), 16):
        ks = aes256_encrypt_block(counter.to_bytes(16, "big"), rks)
        counter = (counter + 1) & mask_128
        chunk = data[off : off + 16]
        for j, b in enumerate(chunk):
            out[off + j] = b ^ ks[j]
    return bytes(out)


def _derive_keys(password: str, salt: bytes, iterations: int) -> tuple[bytes, bytes]:
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations, dklen=64)
    return dk[:32], dk[32:]


def is_encrypted_backup(raw_bytes: bytes) -> bool:
    """Return True if ``raw_bytes`` is an InnerCompass AES-256 encrypted backup envelope."""
    try:
        obj = json.loads(raw_bytes.decode("utf-8-sig", errors="strict"))
        return isinstance(obj, dict) and obj.get("schema") == ENCRYPTED_SCHEMA
    except Exception:  # noqa: BLE001
        return False


def encrypt_backup_bytes(plain_bytes: bytes, password: str) -> bytes:
    """Compress & encrypt ``plain_bytes`` into an authenticated JSON envelope."""
    pwd = (password or "").strip()
    if len(pwd) < 4:
        raise ValueError("Backup password must be at least 4 characters.")

    salt = os.urandom(16)
    iv = os.urandom(16)
    k_enc, k_mac = _derive_keys(pwd, salt, KDF_ITERATIONS)

    # Compress before encrypting (keeps backups compact & speeds up pure-Python CTR)
    compressed = zlib.compress(plain_bytes, level=6)
    ct = _aes256_ctr_xor(compressed, k_enc, iv)
    mac = hmac.new(k_mac, _MAC_DOMAIN + salt + iv + ct, hashlib.sha256).digest()

    envelope = {
        "schema": ENCRYPTED_SCHEMA,
        "cipher": "aes_256_ctr_hmac_sha256",
        "kdf": "pbkdf2_hmac_sha256",
        "iterations": KDF_ITERATIONS,
        "compressed": True,
        "salt_b64": base64.b64encode(salt).decode("ascii"),
        "iv_b64": base64.b64encode(iv).decode("ascii"),
        "ct_b64": base64.b64encode(ct).decode("ascii"),
        "mac_b64": base64.b64encode(mac).decode("ascii"),
    }
    return json.dumps(envelope, ensure_ascii=False, indent=2).encode("utf-8")


def decrypt_backup_bytes(raw_bytes: bytes, password: str) -> bytes:
    """Verify HMAC-SHA256 & decrypt an InnerCompass encrypted backup envelope."""
    obj = json.loads(raw_bytes.decode("utf-8-sig", errors="strict"))
    if not isinstance(obj, dict) or obj.get("schema") != ENCRYPTED_SCHEMA:
        raise ValueError("Not an encrypted InnerCompass backup")

    pwd = (password or "").strip()
    if not pwd:
        raise ValueError("Password is required")

    iters = int(obj.get("iterations", KDF_ITERATIONS))
    if iters < 10_000 or iters > 2_000_000:
        raise ValueError("Unsupported KDF iteration count")

    salt = base64.b64decode(obj["salt_b64"])
    iv = base64.b64decode(obj["iv_b64"])
    ct = base64.b64decode(obj["ct_b64"])
    expected_mac = base64.b64decode(obj["mac_b64"])

    k_enc, k_mac = _derive_keys(pwd, salt, iters)
    actual_mac = hmac.new(k_mac, _MAC_DOMAIN + salt + iv + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(actual_mac, expected_mac):
        raise ValueError("Incorrect password or corrupted backup file")

    pt = _aes256_ctr_xor(ct, k_enc, iv)
    if obj.get("compressed", False):
        return zlib.decompress(pt)
    return pt
