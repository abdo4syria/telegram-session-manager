import pytest
from cryptography.exceptions import InvalidTag

from app.crypto import decrypt_bytes, encrypt_bytes, hash_token, tokens_match

KEY = b"k" * 32


def test_encrypt_decrypt_roundtrip():
    blob = encrypt_bytes(KEY, b"secret-session")
    assert blob != b"secret-session"
    assert decrypt_bytes(KEY, blob) == b"secret-session"


def test_encrypt_uses_unique_nonce():
    first = encrypt_bytes(KEY, b"x")
    second = encrypt_bytes(KEY, b"x")
    assert first[:12] != second[:12]
    assert first[12:] != second[12:]


def test_decrypt_rejects_tampered_ciphertext():
    blob = bytearray(encrypt_bytes(KEY, b"x"))
    blob[-1] ^= 0xFF
    with pytest.raises(InvalidTag):
        decrypt_bytes(KEY, bytes(blob))


def test_decrypt_rejects_wrong_key():
    blob = encrypt_bytes(KEY, b"x")
    with pytest.raises(InvalidTag):
        decrypt_bytes(b"z" * 32, blob)


def test_hash_token_is_stable_and_comparable():
    digest = hash_token("abc")
    assert digest == hash_token("abc")
    assert tokens_match("abc", digest)
    assert not tokens_match("abd", digest)
