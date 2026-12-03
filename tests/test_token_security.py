import pytest
from cryptography.fernet import Fernet

from domain.token_security import TokenCipher, TokenEncryptionError


def test_cipher_round_trip_and_ciphertext_is_not_plaintext():
    cipher = TokenCipher(Fernet.generate_key().decode("ascii"))
    token = "header.payload.signature"
    encrypted = cipher.encrypt(token)
    assert token.encode() not in encrypted
    assert cipher.decrypt(encrypted) == token


def test_invalid_encryption_key_is_rejected():
    with pytest.raises(TokenEncryptionError):
        TokenCipher("not-a-fernet-key")


def test_wrong_key_cannot_decrypt():
    first = TokenCipher(Fernet.generate_key().decode("ascii"))
    second = TokenCipher(Fernet.generate_key().decode("ascii"))
    with pytest.raises(TokenEncryptionError):
        second.decrypt(first.encrypt("secret"))