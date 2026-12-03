"""Symmetric encryption of pulled MoneyLine data (the repository is public, so data is never published in plaintext).

Pinned choice: AES-256-GCM via the ``cryptography`` package (requirements.txt). The 32-byte key is derived from the
owner's DATA_KEY secret (GitHub environment secret; the cloud session holds the same value as MONEYLINE_DATA_KEY) with
scrypt and a random per-file salt. File format: b"MLG1" + salt(16) + nonce(12) + ciphertext+tag. A fixed label (AAD) is authenticated
with the data; the file name is NOT bound (the request id inside the payload identifies the pull). This key can decrypt odds data only; it cannot spend credits.
There is no openssl fallback: if ``cryptography`` is missing the workflow fails closed.
"""
from __future__ import annotations

import os

MAGIC = b"MLG1"
AAD = b"nflbet-moneyline-pull-v1"


class CryptError(RuntimeError):
    pass


def _key(secret: str, salt: bytes) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    return Scrypt(salt=salt, length=32, n=2 ** 14, r=8, p=1).derive(secret.encode("utf-8"))


def _check(secret) -> str:
    if not isinstance(secret, str) or len(secret) < 16:
        raise CryptError("data key missing or too short (need >= 16 characters)")
    return secret


def encrypt(data: bytes, secret: str) -> bytes:
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        raise CryptError("the `cryptography` package is not installed") from None
    secret = _check(secret)
    salt, nonce = os.urandom(16), os.urandom(12)
    return MAGIC + salt + nonce + AESGCM(_key(secret, salt)).encrypt(nonce, data, AAD)


def decrypt(blob: bytes, secret: str) -> bytes:
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        raise CryptError("the `cryptography` package is not installed") from None
    secret = _check(secret)
    if not blob.startswith(MAGIC) or len(blob) < 4 + 16 + 12 + 16:
        raise CryptError("not an encrypted MoneyLine pull")
    salt, nonce, ct = blob[4:20], blob[20:32], blob[32:]
    try:
        return AESGCM(_key(secret, salt)).decrypt(nonce, ct, AAD)
    except Exception:
        raise CryptError("decryption failed (wrong key or corrupted data)") from None
