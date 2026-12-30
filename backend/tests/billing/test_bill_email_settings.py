"""Society Gmail settings API: who may do what, and that the App Password never leaves the database encrypted form.
No mail is sent: the delivery call is replaced, except in the transport tests, which use a local server."""
import json
import logging
import smtplib
from datetime import datetime, timedelta

import pytest
from cryptography.fernet import Fernet

from app.core import secret_box
from app.core.config import settings
from app.models.audit_log import AuditLog
from app.modules.billing.models.email import BillEmailLog, SocietyEmailSettings
from app.services.audit_service import AuditService
from app.services.email_service import AccountDeliveryError, EmailService
from tests.conftest import make_society, make_user, place_in

PASSWORD = "abcdefghijklmnop"                        # a made-up value of the right shape
BODY = {"gmail_address": "Office@Society.test", "sender_name": "Green Park CHS", "app_password": "abcd efgh ijkl mnop"}
ROLES = ["Society Admin", "Committee Chairman", "Committee Secretary", "Committee Treasurer", "Committee Member",
         "Manager", "Accounts Entry", "Security Supervisor", "Security Staff", "Resident", "Tenant"]
OFFICE = set(ROLES[:6])


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_CREDENTIALS_KEY", Fernet.generate_key().decode())


@pytest.fixture
def sent(monkeypatch):
    calls = []
    monkeypatch.setattr(EmailService, "deliver_with_account",
                        classmethod(lambda cls, message, **kw: calls.append((message, kw))))
    return calls


@pytest.fixture
def society(db):
    return make_society(db, "Green Park")


def _login(db, society, role, email=None, superadmin=False):
    who = make_user(db, email or f"{role.lower().replace(' ', '.')}@{society.id.hex[:6]}.test", role=role)
    who["user"].is_superadmin = superadmin
    if superadmin:
        db.commit()
        return who
    return place_in(db, who, society)


@pytest.fixture
def admin(db, society):
    return _login(db, society, "Society Admin")


@pytest.fixture
def platform(db, society):
    return _login(db, society, "Platform Admin", email="platform@duxos.test", superadmin=True)


def _url(society, tail=""):
    return f"/api/v1/billing/email-settings/{society.id}{tail}"


def _save(client, society, who, **changes):
    return client.put(_url(society), json={**BODY, **changes}, headers=who["headers"])


def _row(db, society):
    db.expire_all()
    return db.query(SocietyEmailSettings).filter_by(society_id=society.id).first()


def _audits(db):
    return db.query(AuditLog).filter_by(module="billing_email").order_by(AuditLog.created_at).all()


# ── the password stays secret ────────────────────────────────────────────────

def test_saved_password_is_encrypted_and_never_returned_logged_or_audited(client, db, society, admin, sent, caplog):
    with caplog.at_level(logging.DEBUG):
        saved = _save(client, society, admin, is_enabled=True)
        read = client.get(_url(society), headers=admin["headers"])
        tested = client.post(_url(society, "/test"), headers=admin["headers"])

    assert (saved.status_code, read.status_code, tested.status_code) == (200, 200, 200)
    stored = _row(db, society).app_password_encrypted
    assert PASSWORD not in stored and secret_box.decrypt(stored) == PASSWORD
    audit = json.dumps([[a.old_values, a.new_values, a.notes] for a in _audits(db)])
    for text in (saved.text, read.text, tested.text, caplog.text, audit):
        assert PASSWORD not in text and "abcd efgh" not in text and stored not in text
    assert read.json()["has_password"] is True and "app_password" not in read.json()
    assert read.json()["gmail_address"] == "office@society.test"


@pytest.mark.parametrize("changes", [{"app_password": "My-Normal-Passw0rd!"}, {"app_password": "abcdefghijklmnopq"},
                                     {"daily_limit": 0}, {"gmail_address": "not-an-address"}, {"sender_name": "  "}])
def test_a_refused_request_does_not_echo_the_password(client, db, society, admin, changes):
    refused = _save(client, society, admin, **changes)

    assert refused.status_code == 422
    assert changes.get("app_password", BODY["app_password"]) not in refused.text
    assert _row(db, society) is None


def test_leaving_the_password_out_keeps_it_but_a_new_address_needs_one(client, db, society, admin):
    _save(client, society, admin, is_enabled=True, daily_limit=50)
    before = _row(db, society).app_password_encrypted

    kept = client.put(_url(society), json={"gmail_address": BODY["gmail_address"], "sender_name": "New name"},
                      headers=admin["headers"])
    moved = client.put(_url(society), json={"gmail_address": "other@society.test", "sender_name": "New name"},
                       headers=admin["headers"])

    assert kept.status_code == 200 and moved.status_code == 400
    row = _row(db, society)
    assert (row.app_password_encrypted, row.sender_name, row.is_enabled, row.daily_limit) == (before, "New name", True, 50)
    assert row.gmail_address == "office@society.test"


def test_the_first_save_needs_a_password(client, db, society, admin):
    refused = client.put(_url(society), json={"gmail_address": "a@society.test", "sender_name": "Office"},
                         headers=admin["headers"])

    assert refused.status_code == 400 and _row(db, society) is None


def test_without_the_encryption_key_nothing_is_saved(client, db, society, admin, monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_CREDENTIALS_KEY", "")

    refused = _save(client, society, admin)

    assert refused.status_code == 503 and PASSWORD not in refused.text
    assert _row(db, society) is None and _audits(db) == []


def test_line_breaks_cannot_reach_a_mail_header(client, db, society, admin, sent):
    _save(client, society, admin, sender_name="Office\r\nBcc: someone@evil.test")
    client.post(_url(society, "/test"), headers=admin["headers"])

    message = sent[0][0]
    assert "\n" not in _row(db, society).sender_name and message["Bcc"] is None
    assert "\nBcc:" not in message.as_string()


# ── who may do what ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("role", ROLES)
def test_access_by_role(client, db, society, admin, sent, role):
    _save(client, society, admin)
    who = admin if role == "Society Admin" else _login(db, society, role)
    is_admin = role == "Society Admin"

    assert client.get(_url(society), headers=who["headers"]).status_code == (200 if role in OFFICE else 403)
    assert _save(client, society, who).status_code == (200 if is_admin else 403)
    assert client.post(_url(society, "/test"), headers=who["headers"]).status_code == (200 if is_admin else 403)
    assert client.delete(_url(society), headers=who["headers"]).status_code == (204 if is_admin else 403)
    assert len(sent) == (1 if is_admin else 0)


def test_the_admin_permission_given_to_another_role_grants_nothing(client, db, society, sent):
    from app.models.permission import Permission, RolePermission
    from app.models.rbac.grant_events import GrantEvent, GrantEventType
    manager = _login(db, society, "Manager")
    admin_permission = db.query(Permission).filter_by(code="admin").one()
    role_id = manager["user"].user_roles[0].role_id
    event = GrantEvent(event_type=GrantEventType.ORDINARY_GRANT, role_id=role_id)
    db.add(event)
    db.flush()
    db.add(RolePermission(role_id=role_id, permission_id=admin_permission.id, originating_grant_event_id=event.id))
    db.commit()

    assert _save(client, society, manager).status_code == 403
    assert client.post(_url(society, "/test"), headers=manager["headers"]).status_code == 403


def test_platform_admin_may_save_and_test_but_not_remove(client, db, society, platform, sent):
    assert _save(client, society, platform).status_code == 200
    assert client.get(_url(society), headers=platform["headers"]).status_code == 200
    assert client.post(_url(society, "/test"), headers=platform["headers"]).status_code == 200
    assert client.delete(_url(society), headers=platform["headers"]).status_code == 403

    assert _row(db, society) is not None
    assert {a.user_email for a in _audits(db)} == {"platform@duxos.test"}
    assert all(a.new_values["society_id"] == str(society.id) for a in _audits(db))


def test_another_society_is_refused_on_every_route(client, db, society, admin, sent):
    other = make_society(db, "Blue Hills")
    theirs = _login(db, other, "Society Admin")
    _save(client, society, admin)

    calls = [client.get(_url(society), headers=theirs["headers"]), _save(client, society, theirs),
             client.post(_url(society, "/test"), headers=theirs["headers"]),
             client.delete(_url(society), headers=theirs["headers"])]

    assert [c.status_code for c in calls] == [403, 403, 403, 403]
    assert _row(db, society).gmail_address == "office@society.test" and sent == []


def test_signing_in_is_required(client, society):
    assert client.get(_url(society)).status_code in (401, 403)


# ── removing ─────────────────────────────────────────────────────────────────

def test_removing_deletes_the_password_cancels_the_queue_and_keeps_history(client, db, society, admin):
    _save(client, society, admin)
    db.add_all([BillEmailLog(society_id=society.id, invoice_number="I-1", status="queued", send_no=1),
                BillEmailLog(society_id=society.id, invoice_number="I-2", status="sent", send_no=1)])
    db.commit()

    removed = client.delete(_url(society), headers=admin["headers"])

    assert removed.status_code == 204 and _row(db, society) is None
    logs = {l.invoice_number: (l.status, l.error_code) for l in db.query(BillEmailLog)}
    assert logs == {"I-1": ("failed", "cancelled"), "I-2": ("sent", None)}
    assert client.get(_url(society), headers=admin["headers"]).json()["configured"] is False
    assert client.delete(_url(society), headers=admin["headers"]).status_code == 404


def test_a_change_that_cannot_be_audited_does_not_happen(client, db, society, admin, monkeypatch):
    _save(client, society, admin)

    def broken(request):
        raise RuntimeError("audit store down")
    monkeypatch.setattr(AuditService, "_get_ua", staticmethod(broken))

    codes = []
    for attempt in (lambda: _save(client, society, admin, sender_name="Changed"),
                    lambda: client.delete(_url(society), headers=admin["headers"])):
        request_transaction = db.begin_nested()      # closing a request's session discards what it did not commit
        codes.append(attempt().status_code)
        request_transaction.rollback()

    assert codes == [500, 500]
    assert _row(db, society).sender_name == "Green Park CHS" and len(_audits(db)) == 1


# ── connection test ──────────────────────────────────────────────────────────

def test_the_test_goes_to_the_caller_through_gmail_only(client, db, society, admin, sent):
    _save(client, society, admin, reply_to="accounts@society.test")

    result = client.post(_url(society, "/test"), headers=admin["headers"]).json()

    (message, account), = sent
    assert result["ok"] is True and result["stage"] is None
    assert account == {"host": "smtp.gmail.com", "port": 587, "username": "office@society.test", "password": PASSWORD}
    assert message["To"] == admin["user"].email and message["Reply-To"] == "accounts@society.test"
    assert _row(db, society).last_test_ok is True


@pytest.mark.parametrize("stage", ["connect", "tls", "login", "send"])
def test_a_failed_test_says_where_without_server_text(client, db, society, admin, monkeypatch, stage):
    def fail(cls, message, **kw):
        raise AccountDeliveryError(stage, "SMTPSomething")
    monkeypatch.setattr(EmailService, "deliver_with_account", classmethod(fail))
    _save(client, society, admin)

    result = client.post(_url(society, "/test"), headers=admin["headers"])

    assert result.status_code == 200 and result.json()["ok"] is False and result.json()["stage"] == stage
    assert "SMTPSomething" not in result.text
    row = _row(db, society)
    assert row.last_test_ok is False and row.last_test_error == result.json()["message"]
    assert _audits(db)[-1].new_values["failed_stage"] == stage


def test_only_one_test_a_minute(client, db, society, admin, sent):
    _save(client, society, admin)
    first = client.post(_url(society, "/test"), headers=admin["headers"])
    again = client.post(_url(society, "/test"), headers=admin["headers"])
    _save(client, society, admin)                    # saving again must not reset the wait
    after_save = client.post(_url(society, "/test"), headers=admin["headers"])

    assert [first.status_code, again.status_code, after_save.status_code] == [200, 429, 429] and len(sent) == 1
    _row(db, society).last_test_at = datetime.utcnow() - timedelta(seconds=61)
    db.commit()
    assert client.post(_url(society, "/test"), headers=admin["headers"]).status_code == 200


def test_testing_needs_saved_settings_and_an_address_for_the_caller(client, db, society, admin, sent):
    assert client.post(_url(society, "/test"), headers=admin["headers"]).status_code == 404
    _save(client, society, admin)
    admin["user"].email = "society_admin.9000000000@duxos.local"
    db.commit()

    assert client.post(_url(society, "/test"), headers=admin["headers"]).status_code == 400 and sent == []


def test_a_password_that_cannot_be_read_is_reported_and_not_used(client, db, society, admin, sent, monkeypatch):
    _save(client, society, admin)
    monkeypatch.setattr(settings, "EMAIL_CREDENTIALS_KEY", Fernet.generate_key().decode())

    assert client.post(_url(society, "/test"), headers=admin["headers"]).status_code == 503 and sent == []


# ── the transport ────────────────────────────────────────────────────────────

class _Smtp:
    fail_at, steps = None, []

    def __init__(self, host, port, timeout):
        self._step("connect")

    def _step(self, name):
        type(self).steps.append(name)
        if self.fail_at == name:
            raise smtplib.SMTPAuthenticationError(535, b"secret server text") if name == "login" else OSError("boom")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._step("quit")

    def starttls(self, context):
        assert context.check_hostname and context.verify_mode.name == "CERT_REQUIRED"
        self._step("tls")

    def login(self, user, password):
        self._step("login")

    def sendmail(self, sender, to, message):
        self._step("send")


@pytest.mark.parametrize("fail_at", ["connect", "tls", "login", "send", "quit", None])
def test_account_delivery_reports_the_stage_and_never_goes_on(monkeypatch, fail_at):
    from email.mime.multipart import MIMEMultipart
    fake = type("Fake", (_Smtp,), {"fail_at": fail_at, "steps": []})
    monkeypatch.setattr(smtplib, "SMTP", fake)
    message = MIMEMultipart()
    message["To"] = "a@b.test"
    send = lambda: EmailService.deliver_with_account(message, host="h", port=587, username="u@b.test", password=PASSWORD)

    if fail_at in (None, "quit"):          # accepted by the server: a failed goodbye is not a failed send
        send()
        return
    with pytest.raises(AccountDeliveryError) as caught:
        send()
    assert caught.value.stage == fail_at and "secret server text" not in str(caught.value)
    assert caught.value.__context__ is None
    order = ["connect", "tls", "login", "send"]
    assert [s for s in fake.steps if s != "quit"] == order[:order.index(fail_at) + 1]
