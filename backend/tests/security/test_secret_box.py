"""Stored mail passwords are encrypted with a key of their own, and a failure says nothing about the key or value."""
import pytest
from cryptography.fernet import Fernet

from app.core import secret_box
from app.core.config import settings

SECRET = "abcd efgh ijkl mnop"       # the shape of an app password; not a real one


@pytest.fixture
def key(monkeypatch):
    value = Fernet.generate_key().decode()
    monkeypatch.setattr(settings, "EMAIL_CREDENTIALS_KEY", value)
    return value


def _error(call, *args):
    with pytest.raises(secret_box.SecretBoxError) as caught:
        call(*args)
    # No chained exception either: the underlying error can carry the key or the value.
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    return str(caught.value)


def test_round_trip_and_ciphertext_hides_the_value(key):
    first, second = secret_box.encrypt(SECRET), secret_box.encrypt(SECRET)

    assert SECRET not in first and first != second
    assert secret_box.decrypt(first) == secret_box.decrypt(second) == SECRET


@pytest.mark.parametrize("bad_key, message", [
    ("", "EMAIL_CREDENTIALS_KEY is not set"),
    ("   ", "EMAIL_CREDENTIALS_KEY is not set"),
    ("not-a-fernet-key", "EMAIL_CREDENTIALS_KEY is not a valid Fernet key"),
])
def test_without_a_usable_key_nothing_is_encrypted_or_read(monkeypatch, bad_key, message):
    monkeypatch.setattr(settings, "EMAIL_CREDENTIALS_KEY", bad_key)

    assert _error(secret_box.encrypt, SECRET) == message
    assert _error(secret_box.decrypt, "anything") == message


def test_another_key_cannot_read_the_value(key, monkeypatch):
    token = secret_box.encrypt(SECRET)
    monkeypatch.setattr(settings, "EMAIL_CREDENTIALS_KEY", Fernet.generate_key().decode())

    assert _error(secret_box.decrypt, token) == "The stored secret cannot be read with this EMAIL_CREDENTIALS_KEY"


@pytest.mark.parametrize("damaged", ["", "not-a-token", "né"])
def test_damaged_value_is_refused(key, damaged):
    assert _error(secret_box.decrypt, damaged) == "The stored secret cannot be read with this EMAIL_CREDENTIALS_KEY"


def test_the_secret_key_for_logins_is_not_used(monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_CREDENTIALS_KEY", "")
    monkeypatch.setattr(settings, "SECRET_KEY", Fernet.generate_key().decode())

    assert _error(secret_box.encrypt, SECRET) == "EMAIL_CREDENTIALS_KEY is not set"


def test_a_value_that_cannot_be_encoded_is_refused_without_quoting_it(key):
    assert _error(secret_box.encrypt, "dummy\udc80value") == "The secret holds a character that cannot be stored"


def test_a_key_with_stray_characters_is_refused(monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_CREDENTIALS_KEY", "k\u00e9" * 22)

    assert _error(secret_box.encrypt, SECRET) == "EMAIL_CREDENTIALS_KEY is not a valid Fernet key"


def test_an_altered_token_is_refused(key):
    token = secret_box.encrypt(SECRET)
    altered = token[:-8] + ("A" if token[-8] != "A" else "B") + token[-7:]

    assert _error(secret_box.decrypt, altered) == "The stored secret cannot be read with this EMAIL_CREDENTIALS_KEY"
