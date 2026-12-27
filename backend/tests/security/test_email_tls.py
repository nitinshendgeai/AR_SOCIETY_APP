"""The platform mail sender must verify the SMTP server's certificate before it sends the login.

The login must never travel unencrypted, and logs must carry no credential and no recipient address.

These run a real STARTTLS handshake against a small local SMTP server, with throw-away certificates made for each
run. SSL_CERT_FILE points Python's default context at the test authority, which is how a deployment would add one.
No real mail provider or credential is used.
"""
import base64
import datetime
import logging
import smtplib
import socket
import ssl
import threading

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from app.core.config import settings
from app.services.email_service import EmailService
from app.services.registration_notice import notify_new_society

USERNAME = "mailer@example.test"
PASSWORD = "not-a-real-password"


# ── throw-away certificates ──────────────────────────────────────────────────

def _name(cn):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _certificate(subject, key, issuer, issuer_key, *extensions):
    now = datetime.datetime.now(datetime.timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(key.public_key())
               .serial_number(x509.random_serial_number())
               .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=1))
               .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
               .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()),
                              critical=False))
    for extension, critical in extensions:
        builder = builder.add_extension(extension, critical=critical)
    return builder.sign(issuer_key, hashes.SHA256())


def _usage(*, ca):
    return x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                         data_encipherment=False, key_agreement=False, key_cert_sign=ca, crl_sign=ca,
                         encipher_only=False, decipher_only=False)


def _authority(cn):
    key = ec.generate_private_key(ec.SECP256R1())
    cert = _certificate(_name(cn), key, _name(cn), key,
                        (x509.BasicConstraints(ca=True, path_length=None), True), (_usage(ca=True), True))
    return cert, key


def _server_files(tmp_path, host, authority):
    ca_cert, ca_key = authority
    key = ec.generate_private_key(ec.SECP256R1())
    cert = _certificate(_name(host), key, ca_cert.subject, ca_key,
                        (x509.BasicConstraints(ca=False, path_length=None), True), (_usage(ca=False), True),
                        (x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False),
                        (x509.SubjectAlternativeName([x509.DNSName(host)]), False))
    cert_file, key_file = tmp_path / f"{host}.pem", tmp_path / f"{host}.key"
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    return cert_file, key_file


# ── a minimal SMTP server that records what the client sent ──────────────────

class FakeSmtpServer:
    def __init__(self, cert_file, key_file, offer_starttls=True, replies=None):
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(cert_file, key_file)
        self.offer_starttls = offer_starttls
        self.replies = replies or {}    # verb -> line sent back instead of success
        self.commands = []          # (encrypted, command line)
        self.message = ""
        self.done = threading.Event()
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.listener.settimeout(10)
        self.port = self.listener.getsockname()[1]
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def verbs(self):
        return [line.split()[0].upper() for _, line in self.commands]

    def close(self):
        self.listener.close()
        self.thread.join(timeout=10)

    def _serve(self):
        try:
            conn, _ = self.listener.accept()
            conn.settimeout(10)
            self._talk(conn)
        except OSError:             # includes the client refusing the handshake
            pass
        finally:
            self.done.set()

    def _talk(self, conn):
        encrypted, reader = False, conn.makefile("rb")
        conn.sendall(b"220 test ESMTP\r\n")
        while True:
            line = reader.readline().decode().rstrip("\r\n")
            if not line:
                return
            self.commands.append((encrypted, line))
            verb = line.split()[0].upper()
            if verb in self.replies:
                conn.sendall(f"{self.replies[verb]}\r\n".encode())
            elif verb == "EHLO":
                extensions = ["test", "AUTH PLAIN"]
                if self.offer_starttls and not encrypted:
                    extensions.insert(1, "STARTTLS")
                reply = "".join(f"250-{e}\r\n" for e in extensions[:-1]) + f"250 {extensions[-1]}\r\n"
                conn.sendall(reply.encode())
            elif verb == "STARTTLS":
                conn.sendall(b"220 go ahead\r\n")
                conn = self.context.wrap_socket(conn, server_side=True)
                encrypted, reader = True, conn.makefile("rb")
            elif verb == "AUTH":
                conn.sendall(b"235 ok\r\n")
            elif verb == "DATA":
                conn.sendall(b"354 send it\r\n")
                lines = []
                while (data := reader.readline()) not in (b".\r\n", b""):
                    lines.append(data.decode())
                self.message = "".join(lines)
                conn.sendall(f"{self.replies.get('END_OF_DATA', '250 queued')}\r\n".encode())
            elif verb == "QUIT":
                conn.sendall(b"221 bye\r\n")
                return
            else:
                conn.sendall(b"250 ok\r\n")


@pytest.fixture
def trusted_ca(tmp_path, monkeypatch):
    cert, key = _authority("Trusted Test CA")
    bundle = tmp_path / "trusted-ca.pem"
    bundle.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    monkeypatch.setenv("SSL_CERT_FILE", str(bundle))
    return cert, key


@pytest.fixture
def smtp_server(tmp_path, monkeypatch):
    """Start a server with a certificate for `host`, signed by `authority`, and point the settings at it."""
    servers = []

    def start(authority, host="localhost", **kwargs):
        server = FakeSmtpServer(*_server_files(tmp_path, host, authority), **kwargs)
        servers.append(server)
        for name, value in {"SMTP_HOST": "localhost", "SMTP_PORT": server.port, "SMTP_USERNAME": USERNAME,
                            "SMTP_PASSWORD": PASSWORD, "SMTP_FROM_EMAIL": "no-reply@example.test",
                            "SMTP_USE_TLS": True}.items():
            monkeypatch.setattr(settings, name, value)
        monkeypatch.setattr(EmailService, "run_in_background", False)
        return server

    yield start
    for server in servers:
        server.close()


def _send():
    return EmailService.send("admin@example.test", "Hello", "Body text")


def _assert_nothing_sensitive_sent(server):
    assert server.done.wait(10)
    assert not {"AUTH", "MAIL", "RCPT", "DATA"} & set(server.verbs())


def _assert_no_credential_in(text):
    encoded = base64.b64encode(f"\0{USERNAME}\0{PASSWORD}".encode()).decode()
    assert PASSWORD not in text and encoded not in text


# ── tests ────────────────────────────────────────────────────────────────────

def test_verified_tls_delivers_and_logs_in_only_after_encryption(trusted_ca, smtp_server):
    server = smtp_server(trusted_ca)

    assert _send() is True

    assert server.done.wait(10)
    assert server.verbs() == ["EHLO", "STARTTLS", "EHLO", "AUTH", "MAIL", "RCPT", "DATA", "QUIT"]
    assert all(encrypted for encrypted, line in server.commands if line.upper().startswith("AUTH"))
    assert "Subject: Hello" in server.message and "Body text" in server.message


def test_starttls_is_given_a_verifying_context(trusted_ca, smtp_server, monkeypatch):
    smtp_server(trusted_ca)
    seen, original = [], smtplib.SMTP.starttls

    def spy(self, *args, **kwargs):
        seen.append(kwargs.get("context"))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(smtplib.SMTP, "starttls", spy)

    assert _send() is True
    assert len(seen) == 1
    assert seen[0].verify_mode == ssl.CERT_REQUIRED and seen[0].check_hostname is True


@pytest.mark.parametrize("case, host, reason", [
    ("untrusted", "localhost", "unable to get local issuer certificate"),
    ("wrong_host", "mail.example.test", "Hostname mismatch"),
])
def test_bad_certificate_stops_before_login(trusted_ca, smtp_server, caplog, case, host, reason):
    authority = trusted_ca if case == "wrong_host" else _authority("Unknown CA")
    server = smtp_server(authority, host=host)

    with caplog.at_level(logging.DEBUG):
        assert _send() is False             # send() never raises

    _assert_nothing_sensitive_sent(server)
    assert server.verbs() == ["EHLO", "STARTTLS"]       # one attempt, no unverified retry
    assert "CERTIFICATE_VERIFY_FAILED" in caplog.text and reason in caplog.text
    _assert_no_credential_in(caplog.text)


def test_server_without_starttls_gets_no_login(trusted_ca, smtp_server, caplog):
    server = smtp_server(trusted_ca, offer_starttls=False)

    with caplog.at_level(logging.DEBUG):
        assert _send() is False

    _assert_nothing_sensitive_sent(server)
    assert _email_log(caplog) == ["[email] delivery failed: SMTPNotSupportedError"]
    _assert_no_credential_in(caplog.text)


def _email_log(caplog):
    return [r.getMessage() for r in caplog.records if r.name == "app.services.email_service"]


def _without_login(monkeypatch):
    monkeypatch.setattr(settings, "SMTP_USERNAME", "")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "")


def _configure_without_server(monkeypatch, **overrides):
    """Settings for a send that must be refused before any connection; returns the connections attempted."""
    values = {"SMTP_HOST": "localhost", "SMTP_PORT": 9, "SMTP_USERNAME": USERNAME, "SMTP_PASSWORD": PASSWORD,
              "SMTP_FROM_EMAIL": "no-reply@example.test", "SMTP_USE_TLS": True, **overrides}
    for name, value in values.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(EmailService, "run_in_background", False)
    attempts = []
    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: attempts.append(a))
    return attempts


def test_login_is_never_sent_without_tls(monkeypatch, caplog):
    attempts = _configure_without_server(monkeypatch, SMTP_USE_TLS=False)

    with caplog.at_level(logging.DEBUG):
        assert _send() is False

    assert attempts == []
    assert _email_log(caplog) == ["[email] delivery refused: SMTP login requires SMTP_USE_TLS=true"]


@pytest.mark.parametrize("use_tls, expected", [
    (False, ["EHLO", "MAIL", "RCPT", "DATA", "QUIT"]),
    (True, ["EHLO", "STARTTLS", "EHLO", "MAIL", "RCPT", "DATA", "QUIT"]),
])
def test_sending_without_a_login_still_works(trusted_ca, smtp_server, monkeypatch, use_tls, expected):
    server = smtp_server(trusted_ca)
    _without_login(monkeypatch)
    monkeypatch.setattr(settings, "SMTP_USE_TLS", use_tls)

    assert _send() is True

    assert server.done.wait(10)
    assert server.verbs() == expected


def test_refused_starttls_gets_no_login(trusted_ca, smtp_server, caplog):
    server = smtp_server(trusted_ca, replies={"STARTTLS": "454 TLS not available"})

    with caplog.at_level(logging.DEBUG):
        assert _send() is False

    _assert_nothing_sensitive_sent(server)
    assert _email_log(caplog) == ["[email] delivery failed: SMTPResponseException (SMTP 454)"]


@pytest.mark.parametrize("setting, value", [
    ("SMTP_PASSWORD", "zq7\u00e9Kx9"),
    ("SMTP_USERNAME", "m\u00e9iler@example.test"),
])
def test_non_ascii_credentials_are_refused_without_revealing_them(monkeypatch, caplog, setting, value):
    attempts = _configure_without_server(monkeypatch, **{setting: value})

    with caplog.at_level(logging.DEBUG):
        assert _send() is False

    assert attempts == []
    # The whole message is fixed text, so it can hold no character, fragment or position.
    assert _email_log(caplog) == ["[email] delivery refused: SMTP username and password must be ASCII"]
    assert value not in caplog.text and "codec" not in caplog.text


def test_server_reply_echoing_the_login_is_not_logged(trusted_ca, smtp_server, caplog):
    echoed = base64.b64encode(f"\0{USERNAME}\0{PASSWORD}".encode()).decode()
    smtp_server(trusted_ca, replies={"AUTH": f"535 rejected {echoed} {PASSWORD}"})

    with caplog.at_level(logging.DEBUG):
        assert _send() is False

    assert _email_log(caplog) == ["[email] delivery failed: SMTPAuthenticationError (SMTP 535)"]
    _assert_no_credential_in(caplog.text)


def test_text_of_an_unexpected_error_is_not_logged(trusted_ca, smtp_server, monkeypatch, caplog):
    smtp_server(trusted_ca)

    def explode(self, user, password):
        raise ValueError(f"bad value {password!r}")

    monkeypatch.setattr(smtplib.SMTP, "login", explode)

    with caplog.at_level(logging.DEBUG):
        assert _send() is False

    assert _email_log(caplog) == ["[email] delivery failed: ValueError"]
    _assert_no_credential_in(caplog.text)


def test_refused_recipient_is_not_logged(trusted_ca, smtp_server, caplog):
    smtp_server(trusted_ca, replies={"RCPT": "550 no such user admin@example.test"})

    with caplog.at_level(logging.DEBUG):
        assert _send() is False

    assert _email_log(caplog) == ["[email] delivery failed: SMTPRecipientsRefused"]
    assert "admin@example.test" not in caplog.text


def test_quit_failure_after_acceptance_is_not_a_delivery_failure(trusted_ca, smtp_server, caplog):
    server = smtp_server(trusted_ca, replies={"QUIT": "421 closing admin@example.test"})

    with caplog.at_level(logging.DEBUG):
        assert _send() is True

    assert server.done.wait(10)
    assert server.verbs()[-2:] == ["DATA", "QUIT"] and "Body text" in server.message
    assert _email_log(caplog) == [
        "[email] message accepted by the server, but closing the connection failed: SMTPResponseException (SMTP 421)"]
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


@pytest.mark.parametrize("rejected_at", ["DATA", "END_OF_DATA"])
def test_rejected_message_is_still_a_failure_when_quit_also_fails(trusted_ca, smtp_server, caplog, rejected_at):
    smtp_server(trusted_ca, replies={rejected_at: "554 rejected", "QUIT": "421 closing"})

    with caplog.at_level(logging.DEBUG):
        assert _send() is False

    assert [r.levelno for r in caplog.records if r.name == "app.services.email_service"] == [logging.ERROR]
    assert _email_log(caplog)[0].startswith("[email] delivery failed: ")


def test_skipped_email_logs_no_recipient_or_subject(monkeypatch, caplog):
    monkeypatch.setattr(settings, "SMTP_HOST", "")

    with caplog.at_level(logging.DEBUG):
        assert _send() is False

    assert _email_log(caplog) == ["[email] SMTP not configured, skipping email"]


def test_background_delivery_still_works(trusted_ca, smtp_server, monkeypatch):
    server = smtp_server(trusted_ca)
    monkeypatch.setattr(EmailService, "run_in_background", True)

    assert _send() is True

    assert server.done.wait(10)
    assert "Subject: Hello" in server.message


def test_platform_registration_notice_is_delivered(trusted_ca, smtp_server, monkeypatch):
    server = smtp_server(trusted_ca)
    monkeypatch.setattr(settings, "ADMIN_NOTIFICATION_EMAIL", "owner@example.test")

    class Society:
        id, name, society_code = 1, "Sunrise Heights", "SRH001"

    assert notify_new_society(Society(), how="test") is True

    assert server.done.wait(10)
    assert any("owner@example.test" in line for _, line in server.commands)
    assert "New society registered: Sunrise Heights (SRH001)" in server.message
