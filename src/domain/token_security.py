from cryptography.fernet import Fernet, InvalidToken


class TokenEncryptionError(ValueError):
    """Ошибка шифрования или расшифрования токена WB."""


class TokenCipher:
    def __init__(self, key: str):
        try:
            self._fernet = Fernet(key.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as exc:
            raise TokenEncryptionError("WB token encryption key is invalid") from exc

    def encrypt(self, token: str) -> bytes:
        return self._fernet.encrypt(token.encode("utf-8"))

    def decrypt(self, ciphertext: bytes) -> str:
        try:
            return self._fernet.decrypt(ciphertext).decode("utf-8")
        except (InvalidToken, UnicodeDecodeError) as exc:
            raise TokenEncryptionError("Stored WB token cannot be decrypted") from exc