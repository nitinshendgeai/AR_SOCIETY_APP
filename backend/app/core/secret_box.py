"""Encrypts secrets the app has to use again, such as a society's mail password. (Login passwords are hashed instead.)

The key is EMAIL_CREDENTIALS_KEY, a Fernet key kept apart from SECRET_KEY so that rotating logins does not destroy
stored secrets. Losing or changing it means every stored secret has to be entered again. Make one with:

    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

Errors carry fixed text only: never the key, the value or the underlying exception.
"""
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings


class SecretBoxError(Exception):
    """A secret could not be encrypted or decrypted."""


# Each error is raised after its `except` block has ended, so the underlying exception is not attached to it: a
# UnicodeError holds the whole value being converted.

def _fernet() -> Fernet:
    key = settings.EMAIL_CREDENTIALS_KEY.strip()
    if not key:
        raise SecretBoxError("EMAIL_CREDENTIALS_KEY is not set")
    try:
        return Fernet(key)
    except ValueError:
        pass
    raise SecretBoxError("EMAIL_CREDENTIALS_KEY is not a valid Fernet key")


def encrypt(plaintext: str) -> str:
    box = _fernet()
    try:
        return box.encrypt(plaintext.encode("utf-8")).decode("ascii")
    except UnicodeError:
        pass
    raise SecretBoxError("The secret holds a character that cannot be stored")


def decrypt(token: str) -> str:
    box = _fernet()
    try:
        return box.decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeError):
        pass
    raise SecretBoxError("The stored secret cannot be read with this EMAIL_CREDENTIALS_KEY")
