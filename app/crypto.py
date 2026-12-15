from __future__ import annotations

import hashlib
import hmac
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

NONCE_SIZE = 12
KEY_SIZE = 32


def encrypt_bytes(key: bytes, plaintext: bytes) -> bytes:
    if len(key) != KEY_SIZE:
        raise ValueError("key must be exactly 32 bytes")
    nonce = os.urandom(NONCE_SIZE)
    return nonce + AESGCM(key).encrypt(nonce, plaintext, None)


def decrypt_bytes(key: bytes, blob: bytes) -> bytes:
    if len(key) != KEY_SIZE:
        raise ValueError("key must be exactly 32 bytes")
    if len(blob) < NONCE_SIZE + 16:
        raise ValueError("ciphertext is too short")
    nonce = blob[:NONCE_SIZE]
    return AESGCM(key).decrypt(nonce, blob[NONCE_SIZE:], None)


def hash_token(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


def tokens_match(token: str, expected_hash: bytes) -> bool:
    return hmac.compare_digest(hash_token(token), expected_hash)
