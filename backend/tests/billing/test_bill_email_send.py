"""Emailing one bill: who receives it, who may send it, the duplicate-send table, and the two resident settings.
No mail is sent: the delivery call is replaced."""
import uuid
from datetime import date, datetime, timedelta

import pytest
from cryptography.fernet import Fernet

from app.core import secret_box
from app.core.config import settings
from app.models import BillEmailLog, Resident, ResidentType, SocietyEmailSettings
from app.models.audit_log import AuditLog
from app.models.society import AccountStatus
from app.modules.billing.models.billing import BillingCycle, BillStatus, MaintenanceBill
from app.modules.billing.services import bill_email_send as sending
from app.services.audit_service import AuditService
from app.services.email_service import AccountDeliveryError, EmailService
from tests.conftest import make_flat, make_society, make_user, make_wing, place_in

PASSWORD = "abcdefghijklmnop"


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_CREDENTIALS_KEY", Fernet.generate_key().decode())


class Gmail:
    """Stands in for the delivery call. `fail` is the error the next sends raise."""

    def __init__(self):
        self.sent, self.fail, self.during = [], None, None

    def __call__(self, message, **account):
        if self.during:
            self.during()
        if self.fail:
            raise self.fail
        self.sent.append((message, account))


@pytest.fixture
def gmail(monkeypatch):
    fake = Gmail()
    monkeypatch.setattr(EmailService, "deliver_with_account", classmethod(lambda cls, m, **kw: fake(m, **kw)))
    return fake


def _login(db, society, role, superadmin=False):
    who = make_user(db, f"{uuid.uuid4().hex[:10]}@example.test", role=role)
    if superadmin:
        who["user"].is_superadmin = True
        db.commit()
        return who
    return place_in(db, who, society)


class World:
    def __init__(self, db, name="Green Park", enabled=True):
        self.db = db
        self.society = make_society(db, name)
        self.flat = make_flat(db, make_wing(db, self.society.id).id)
        self.manager = _login(db, self.society, "Manager")
        cycle = BillingCycle(society_id=self.society.id, name="May 2026", cycle_start=date(2026, 5, 1),
                             cycle_end=date(2026, 5, 31), due_date=date(2026, 6, 10))
        db.add(cycle); db.flush()
        self.bill = MaintenanceBill(society_id=self.society.id, cycle_id=cycle.id, flat_id=self.flat.id,
                                    invoice_number=f"INV-{uuid.uuid4().hex[:6]}", bill_status=BillStatus.ISSUED,
                                    bill_date=date(2026, 5, 1), due_date=date(2026, 6, 10))
        db.add(self.bill)
        db.add(SocietyEmailSettings(society_id=self.society.id, gmail_address="office@example.test",
                                    sender_name="Green Park CHS", is_enabled=enabled,
                                    app_password_encrypted=secret_box.encrypt(PASSWORD)))
        db.commit()
        self.count = 0

    def person(self, name, email="", kind=ResidentType.OWNER, **values):
        self.count += 1
        r = Resident(flat_id=self.flat.id, full_name=name, email=email or None, resident_type=kind,
                     created_at=datetime(2026, 1, 1) + timedelta(days=self.count), **values)
        self.db.add(r); self.db.commit()
        return r

    def owner(self, email="owner@example.test", **values):
        return self.person("Primary Owner", email, is_primary=True, **values)

    def send(self, client, who=None, **body):
        return client.post(f"/api/v1/billing/bills/{self.bill.id}/email", json=body or None,
                           headers=(who or self.manager)["headers"])

    def resend(self, client, of, reason="Resident asked again", **extra):
        return self.send(client, resend_of=of, reason=reason, confirm=True, **extra)

    def rows(self):
        self.db.expire_all()
        return self.db.query(BillEmailLog).filter_by(society_id=self.society.id).order_by(BillEmailLog.send_no).all()


@pytest.fixture
def world(db):
    return World(db)


# ── sending ──────────────────────────────────────────────────────────────────

def test_the_primary_owner_gets_the_bill_pdf_once(client, world, gmail):
    owner = world.owner()

    first, again = world.send(client), world.send(client)

    assert first.status_code == 200, first.text
    body = first.json()
    assert (body["status"], body["send_no"], body["recipient_basis"]) == ("sent", 1, "primary_owner")
    assert body["recipient_email"] == "owner@example.test" and body["recipient_name"] == "Primary Owner"
    assert again.json()["id"] == body["id"] and len(gmail.sent) == 1 and len(world.rows()) == 1
    message, account = gmail.sent[0]
    assert message["To"] == owner.email and account["password"] == PASSWORD
    assert world.bill.invoice_number in message["Subject"]
    pdf = message.get_payload()[1]
    assert pdf.get_content_type() == "application/pdf" and pdf.get_payload(decode=True).startswith(b"%PDF")
    assert PASSWORD not in first.text


ALT = dict(kind=ResidentType.CO_OWNER, is_billing_recipient=True)


@pytest.mark.parametrize("primary,expected", [
    (dict(email=""), ("authorised_alternate", "primary_no_email")),
    (dict(email="someone@duxos.local"), ("authorised_alternate", "primary_no_email")),
    (dict(email="not-an-address"), ("authorised_alternate", "primary_no_email")),
    (dict(bill_email_opt_out=True), ("authorised_alternate", "primary_opted_out")),
    (dict(email="", bill_email_opt_out=True), ("authorised_alternate", "primary_opted_out")),
])
def test_an_authorised_alternate_is_used_when_the_primary_owner_cannot(client, world, gmail, primary, expected):
    world.owner(**primary)
    world.person("Unauthorised", "no@example.test", ResidentType.CO_OWNER)
    world.person("Earliest", "first@example.test", **ALT)
    world.person("Later", "second@example.test", **ALT)

    body = world.send(client).json()

    assert (body["recipient_basis"], body["fallback_reason"]) == expected
    assert [m["To"] for m, _ in gmail.sent] == ["first@example.test"]


@pytest.mark.parametrize("people,reason", [
    ([("co", dict(email="co@example.test", **ALT))], "no_primary_owner"),
    ([("primary", dict(email="")), ("co", dict(email="co@example.test", kind=ResidentType.CO_OWNER))],
     "no_email_no_alternate"),
    ([("primary", dict(bill_email_opt_out=True)),
      ("co", dict(email="co@example.test", bill_email_opt_out=True, **ALT))], "primary_opted_out_no_alternate"),
    ([("primary", dict(email="")), ("family", dict(email="kid@example.test", kind=ResidentType.FAMILY))],
     "no_email_no_alternate"),
    ([("primary", dict(email="")), ("gone", dict(email="co@example.test", is_active=False, **ALT))],
     "no_email_no_alternate"),
])
def test_a_bill_with_nobody_eligible_is_skipped_and_says_why(client, world, gmail, people, reason):
    for name, values in people:
        if name == "primary":
            world.owner(**values)
        else:
            world.person(name, **values)

    body = world.send(client).json()

    assert (body["status"], body["skip_reason"], body["send_no"]) == ("skipped", reason, None)
    assert gmail.sent == []


def test_an_address_opted_out_by_another_record_of_the_flat_stays_blocked(client, world, gmail):
    world.owner(email="Same@Example.test")
    world.person("Old record", "same@example.test", ResidentType.FAMILY, bill_email_opt_out=True, is_active=False)

    assert world.send(client).json()["skip_reason"] == "primary_opted_out_no_alternate"
    assert gmail.sent == []


@pytest.mark.parametrize("status,allowed", [
    (BillStatus.DRAFT, False), (BillStatus.GENERATED, False), (BillStatus.CANCELLED, False),
    (BillStatus.ISSUED, True), (BillStatus.PARTIALLY_PAID, True), (BillStatus.OVERDUE, True), (BillStatus.PAID, True),
])
def test_only_issued_bills_are_emailed(client, db, world, gmail, status, allowed):
    world.owner()
    world.bill.bill_status = status
    db.commit()

    assert world.send(client).status_code == (200 if allowed else 409)
    assert len(gmail.sent) == (1 if allowed else 0) and len(world.rows()) == (1 if allowed else 0)


def test_nothing_is_recorded_when_bill_email_is_off_or_the_society_is_closed(client, db, gmail):
    off = World(db, "Off", enabled=False)
    off.owner()
    closed = World(db, "Closed")
    closed.owner()
    platform = _login(db, closed.society, "Platform Admin", superadmin=True)
    closed.society.account_status = AccountStatus.SUSPENDED
    db.commit()

    assert off.send(client).status_code == 409
    assert closed.send(client, platform).status_code == 403
    assert off.rows() == closed.rows() == [] and gmail.sent == []


# ── failures ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("error,status,code", [
    (AccountDeliveryError("connect", "x"), "failed", "connect"),
    (AccountDeliveryError("tls", "x"), "failed", "tls"),
    (AccountDeliveryError("login", "x"), "failed", "login"),
    (AccountDeliveryError("send", "x", refused=True), "failed", "refused"),
    (AccountDeliveryError("send", "x"), "unconfirmed", "unconfirmed"),
])
def test_a_failure_is_failed_only_when_gmail_certainly_did_not_take_it(client, world, gmail, error, status, code):
    world.owner()
    gmail.fail = error

    body = world.send(client).json()

    assert (body["status"], body["error_code"]) == (status, code)


def test_a_failed_send_is_retried_on_the_same_row_and_only_by_retry(client, db, world, gmail):
    world.owner()
    gmail.fail = AccountDeliveryError("login", "x")
    failed = world.send(client).json()
    gmail.fail = None
    url = f"/api/v1/billing/email-logs/{failed['id']}/retry"

    assert world.send(client).status_code == 409 and world.resend(client, failed["id"]).status_code == 409
    retried = client.post(url, headers=world.manager["headers"])

    assert (retried.json()["id"], retried.json()["status"], retried.json()["send_no"]) == (failed["id"], "sent", 1)
    assert retried.json()["attempts"] == 2 and len(gmail.sent) == 1
    assert client.post(url, headers=world.manager["headers"]).status_code == 409
    previous = [a.new_values["previous"] for a in db.query(AuditLog).filter_by(notes="Bill email retry")]
    assert previous[0]["error_code"] == "login"


def test_an_unconfirmed_send_is_repeated_only_by_a_confirmed_resend(client, world, gmail):
    world.owner()
    gmail.fail = AccountDeliveryError("send", "x")
    lost = world.send(client).json()
    gmail.fail = None

    assert world.send(client).json()["status"] == "unconfirmed" and gmail.sent == []
    assert client.post(f"/api/v1/billing/email-logs/{lost['id']}/retry",
                       headers=world.manager["headers"]).status_code == 409
    assert world.resend(client, lost["id"]).json()["send_no"] == 2 and len(gmail.sent) == 1


def test_a_resend_needs_confirmation_and_a_reason_and_happens_once(client, db, world, gmail):
    world.owner()
    first = world.send(client).json()

    assert world.send(client, resend_of=first["id"], reason="again").status_code == 422
    assert world.send(client, resend_of=first["id"], confirm=True, reason="  ").status_code == 422
    second, double_click = world.resend(client, first["id"]).json(), world.resend(client, first["id"]).json()

    assert (second["send_no"], second["resend_of_id"], second["status"]) == (2, first["id"], "sent")
    assert double_click["id"] == second["id"] and len(gmail.sent) == 2
    assert world.send(client).json()["id"] == second["id"]
    third = world.resend(client, second["id"]).json()
    assert third["send_no"] == 3 and world.resend(client, first["id"]).status_code == 409
    audit = db.query(AuditLog).filter_by(notes="Bill email resend confirmed").first()
    assert audit.new_values["reason"] == "Resident asked again" and audit.user_id == world.manager["user"].id


def test_an_opt_out_made_after_queueing_stops_the_send_without_redirecting(client, db, world, gmail, monkeypatch):
    owner = world.owner()
    world.person("Alternate", "alt@example.test", **ALT)
    build = sending.BillingService.generate_bill_pdf

    def opt_out_meanwhile(self, bill_id, *a, **kw):
        pdf = build(self, bill_id, *a, **kw)
        self.db.get(Resident, owner.id).bill_email_opt_out = True
        self.db.commit()
        return pdf

    monkeypatch.setattr(sending.BillingService, "generate_bill_pdf", opt_out_meanwhile)
    body = world.send(client).json()

    assert (body["status"], body["skip_reason"], body["send_no"]) == ("skipped", "no_longer_eligible", 1)
    assert gmail.sent == []
    monkeypatch.setattr(sending.BillingService, "generate_bill_pdf", build)
    again = world.send(client).json()                    # a new request applies the rules afresh, on the same row
    assert (again["id"], again["status"], again["recipient_email"]) == (body["id"], "sent", "alt@example.test")


def test_a_send_abandoned_midway_becomes_unconfirmed_and_is_not_repeated(client, db, world, gmail):
    owner = world.owner()
    row = BillEmailLog(society_id=world.society.id, bill_id=world.bill.id, invoice_number=world.bill.invoice_number,
                       resident_id=owner.id, status="sending", send_no=1,
                       locked_until=datetime.utcnow() - timedelta(minutes=1))
    db.add(row); db.commit()

    body = world.send(client).json()

    assert (body["status"], body["error_code"]) == ("unconfirmed", "unconfirmed") and gmail.sent == []


def test_a_queued_row_nobody_took_up_is_sent_by_the_next_request(client, db, world, gmail):
    owner = world.owner()
    row = BillEmailLog(society_id=world.society.id, bill_id=world.bill.id, invoice_number=world.bill.invoice_number,
                       resident_id=owner.id, recipient_email=owner.email, recipient_basis="primary_owner",
                       status="queued", send_no=1)
    db.add(row); db.commit()

    body = world.send(client).json()
    sending.deliver(db, row.id)                          # a second worker finds nothing to claim

    assert body["status"] == "sent" and len(gmail.sent) == 1


def test_nothing_is_sent_if_the_queue_action_cannot_be_audited(client, db, world, gmail, monkeypatch):
    world.owner()

    def broken(*a, **kw):
        raise RuntimeError("audit table unavailable")

    monkeypatch.setattr(AuditService, "log", staticmethod(broken))
    nested = db.begin_nested()                           # the harness discards the session's work on a rollback
    assert world.send(client).status_code == 500
    nested.rollback()
    assert gmail.sent == [] and world.rows() == []


# ── who may send and see ─────────────────────────────────────────────────────

@pytest.mark.parametrize("role,allowed", [
    ("Society Admin", True), ("Committee Chairman", True), ("Committee Member", True), ("Manager", True),
    ("Accounts Entry", False), ("Security Staff", False), ("Resident", False), ("Tenant", False),
])
def test_only_the_office_emails_bills_and_reads_the_history(client, db, world, gmail, role, allowed):
    world.owner()
    who = _login(db, world.society, role)
    history = f"/api/v1/billing/cycles/{world.bill.cycle_id}/email-log"

    assert world.send(client, who).status_code == (200 if allowed else 403)
    assert client.get(history, headers=who["headers"]).status_code == (200 if allowed else 403)
    assert len(gmail.sent) == (1 if allowed else 0)


def test_another_society_cannot_send_retry_or_read(client, db, gmail):
    ours, theirs = World(db, "Ours"), World(db, "Theirs")
    ours.owner()
    theirs.owner("them@example.test")
    gmail.fail = AccountDeliveryError("login", "x")
    failed = ours.send(client).json()
    gmail.fail = None
    admin = _login(db, theirs.society, "Society Admin")

    assert ours.send(client, admin).status_code == 404
    assert client.post(f"/api/v1/billing/email-logs/{failed['id']}/retry", headers=admin["headers"]).status_code == 404
    assert client.get(f"/api/v1/billing/cycles/{ours.bill.cycle_id}/email-log",
                      headers=admin["headers"]).status_code == 404
    own = client.get(f"/api/v1/billing/cycles/{theirs.bill.cycle_id}/email-log", headers=admin["headers"])
    assert own.json() == [] and gmail.sent == []


def test_a_platform_admin_can_send_and_the_history_names_flat_and_recipient(client, db, world, gmail):
    world.owner()
    platform = _login(db, world.society, "Platform Admin", superadmin=True)

    assert world.send(client, platform).status_code == 200
    rows = client.get(f"/api/v1/billing/cycles/{world.bill.cycle_id}/email-log", headers=platform["headers"]).json()
    assert [(r["flat_label"], r["recipient_name"], r["status"]) for r in rows] == \
        [("Wing A-101", "Primary Owner", "sent")]


# ── the two resident settings ────────────────────────────────────────────────

def _opt(client, who, resident, value, reason=None):
    return client.put(f"/api/v1/residents/{resident.id}/bill-email-preference",
                      json={"opt_out": value, "reason": reason}, headers=who["headers"])


def _flag(client, who, resident, value=True):
    return client.put(f"/api/v1/residents/{resident.id}/billing-recipient",
                      json={"is_billing_recipient": value}, headers=who["headers"])


def _prefs(db, resident):
    db.expire_all()
    r = db.get(Resident, resident.id)
    return r.bill_email_opt_out, r.bill_email_opt_out_by, r.is_billing_recipient


def _pref_audits(db, resident):
    return (db.query(AuditLog).filter_by(notes="Bill email preference", entity_id=str(resident.id))
            .order_by(AuditLog.created_at).all())


def test_a_resident_controls_their_own_opt_out(client, db, world):
    me = _login(db, world.society, "Resident")
    mine = world.owner(user_id=me["user"].id)

    assert _opt(client, me, mine, True).status_code == 200
    assert _prefs(db, mine)[:2] == (True, "resident")
    admin = _login(db, world.society, "Society Admin")
    assert _opt(client, admin, mine, False, "please").status_code == 403       # has a login
    assert _opt(client, me, mine, False).status_code == 200
    assert _prefs(db, mine)[:2] == (False, None)
    audit = _pref_audits(db, mine)[0]
    assert audit.user_id == me["user"].id and audit.new_values["how"] == "resident"
    assert audit.new_values["society_id"] == str(world.society.id)


def test_the_office_records_an_opt_out_only_for_a_resident_without_a_login(client, db, world):
    resident = world.owner()
    other = _login(db, world.society, "Resident")

    assert _opt(client, other, resident, True, "x").status_code == 403
    assert _opt(client, world.manager, resident, True).status_code == 422        # no reason
    assert _opt(client, world.manager, resident, True, "Asked at the office").status_code == 200
    assert _prefs(db, resident)[:2] == (True, "office")
    assert _pref_audits(db, resident)[0].new_values["reason"] == "Asked at the office"
    assert _opt(client, world.manager, resident, False, "Changed their mind").status_code == 200
    assert _prefs(db, resident)[:2] == (False, None)


def test_the_office_cannot_withdraw_what_the_resident_recorded(client, db, world):
    resident = world.owner(bill_email_opt_out=True, bill_email_opt_out_by="resident")

    assert _opt(client, world.manager, resident, False, "x").status_code == 403
    assert _opt(client, world.manager, resident, True, "x").status_code == 200
    assert _prefs(db, resident)[:2] == (True, "resident")


def test_opting_back_in_clears_old_records_of_the_address(client, db, world):
    me = _login(db, world.society, "Resident")
    old = world.person("Old record", "Me@Example.test", bill_email_opt_out=True,
                       bill_email_opt_out_by="resident", is_active=False)
    mine = world.owner("me@example.test", user_id=me["user"].id)

    body = _opt(client, me, mine, False).json()

    assert body["address_still_blocked"] is False and _prefs(db, old)[:2] == (False, None)


def test_opting_back_in_leaves_another_persons_own_choice(client, db, world):
    me, spouse = _login(db, world.society, "Resident"), _login(db, world.society, "Resident")
    theirs = world.person("Spouse", "home@example.test", ResidentType.CO_OWNER, user_id=spouse["user"].id,
                          bill_email_opt_out=True, bill_email_opt_out_by="resident")
    mine = world.owner("home@example.test", user_id=me["user"].id)

    body = _opt(client, me, mine, False).json()

    assert body["address_still_blocked"] is True and _prefs(db, theirs)[0] is True


@pytest.mark.parametrize("role,allowed", [
    ("Society Admin", True), ("Committee Secretary", True), ("Manager", False), ("Accounts Entry", False),
    ("Resident", False),
])
def test_only_admin_or_committee_authorise_a_billing_recipient(client, db, world, role, allowed):
    co = world.person("Co", "co@example.test", ResidentType.CO_OWNER)

    assert _flag(client, _login(db, world.society, role), co).status_code == (200 if allowed else 403)
    assert _prefs(db, co)[2] is allowed and len(_pref_audits(db, co)) == (1 if allowed else 0)


def test_the_flag_is_refused_on_oneself_for_non_owners_platform_admins_and_other_societies(client, db, world):
    admin = _login(db, world.society, "Society Admin")
    mine = world.owner(user_id=admin["user"].id)
    family = world.person("Child", "c@example.test", ResidentType.FAMILY)
    co = world.person("Co", "co@example.test", ResidentType.CO_OWNER)
    platform = _login(db, world.society, "Platform Admin", superadmin=True)
    stranger = _login(db, World(db, "Elsewhere").society, "Society Admin")

    assert _flag(client, admin, mine).status_code == 403
    assert _flag(client, admin, family).status_code == 422
    assert _flag(client, platform, co).status_code == 403
    assert _flag(client, stranger, co).status_code == 404
    assert _opt(client, stranger, co, True, "x").status_code == 404
    assert _opt(client, platform, co, True, "x").status_code == 403
    assert [_prefs(db, r)[2] for r in (mine, family, co)] == [False, False, False]


def test_a_failed_audit_leaves_the_preference_unchanged(client, db, world, monkeypatch):
    co = world.person("Co", "co@example.test", ResidentType.CO_OWNER)
    admin = _login(db, world.society, "Society Admin")
    nested = db.begin_nested()                           # the harness discards the session's work on a rollback

    def broken(*a, **kw):
        raise RuntimeError("audit table unavailable")

    monkeypatch.setattr(AuditService, "log", staticmethod(broken))
    assert _flag(client, admin, co).status_code == 500
    nested.rollback()

    assert _prefs(db, co)[2] is False


def test_ordinary_resident_edits_cannot_set_the_fields(client, db, world):
    admin = _login(db, world.society, "Society Admin")
    co = world.person("Co", "co@example.test", ResidentType.CO_OWNER)
    extra = {"is_billing_recipient": True, "bill_email_opt_out": True, "bill_email_opt_out_by": "office"}

    patched = client.patch(f"/api/v1/residents/{co.id}", json=extra, headers=admin["headers"])
    made = client.post("/api/v1/residents/", headers=admin["headers"],
                       json={"flat_id": str(world.flat.id), "full_name": "New Person", **extra})

    assert patched.status_code == 200 and made.status_code == 201, (patched.text, made.text)
    assert _prefs(db, co) == (False, None, False)
    assert (made.json()["is_billing_recipient"], made.json()["bill_email_opt_out"]) == (False, False)


def test_neighbours_do_not_see_the_flags(client, db, world):
    co = world.person("Co", "co@example.test", ResidentType.CO_OWNER, is_billing_recipient=True)
    neighbour = _login(db, world.society, "Resident")
    url = f"/api/v1/residents/{co.id}"

    seen, office = (client.get(url, headers=w["headers"]).json() for w in (neighbour, world.manager))

    assert seen["is_billing_recipient"] is None and seen["bill_email_opt_out"] is None
    assert office["is_billing_recipient"] is True


@pytest.mark.parametrize("how", ["becomes family", "removed", "moved out", "ownership transferred"])
def test_the_recipient_flag_is_cleared_when_someone_stops_being_an_owner(client, db, world, how):
    admin = _login(db, world.society, "Society Admin")
    co = world.person("Co", "co@example.test", ResidentType.CO_OWNER, is_billing_recipient=True)
    if how == "becomes family":
        r = client.patch(f"/api/v1/residents/{co.id}", json={"resident_type": "family"}, headers=admin["headers"])
    elif how == "removed":
        r = client.delete(f"/api/v1/residents/{co.id}", headers=admin["headers"])
    elif how == "ownership transferred":
        new = world.person("Buyer", "buyer@example.test", ResidentType.CO_OWNER)
        r = client.post("/api/v1/occupancy/ownership-transfer", headers=admin["headers"],
                        json={"flat_id": str(world.flat.id), "new_owner_id": str(new.id), "transfer_date": "2026-06-01"})
    else:
        r = client.post("/api/v1/occupancy/resident/move-out", headers=admin["headers"],
                        json={"flat_id": str(world.flat.id), "resident_id": str(co.id), "move_out_date": "2026-06-01"})

    assert r.status_code < 300, r.text
    assert _prefs(db, co)[2] is False
    assert _pref_audits(db, co)[0].new_values["how"] == "system"


def test_a_society_and_sender_named_in_marathi_make_a_message_that_can_be_sent(client, db, world, gmail):
    world.owner()
    world.society.name = "श्री गणेश सोसायटी"
    db.query(SocietyEmailSettings).filter_by(society_id=world.society.id).update({"sender_name": "सचिव"})
    db.commit()

    assert world.send(client).json()["status"] == "sent"
    wire = gmail.sent[0][0].as_string()
    assert wire.isascii() and "office@example.test" in wire and "owner@example.test" in wire
