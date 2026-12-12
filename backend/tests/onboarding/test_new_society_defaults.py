"""What every new society gets by default: the standard "Accounts Entry" role with its permissions and accounts screens, and a
notice to the platform owner (admin@duxos.in) when a society is registered, however it is registered."""
import pytest

from app.core.config import settings
from app.models.form import Form, RoleForm
from app.models.permission import Permission, RolePermission
from app.models.role import Role
from app.services.email_service import EmailService
from tests.conftest import make_user

REGISTER_URL = "/api/v1/public/register"
FLAT_FORMS = {"visitors", "parcels", "domestic_help", "complaints", "polls", "certificates", "amenities"}
ACCOUNTS_FORMS = {"accounts", "vendor_bills", "bank_reconciliation", "cheque_register", "fd_register"}
PAYLOAD = {
    "society_name": "Defaults Heights", "society_code": "DEF001", "contact_person_name": "Dev Owner",
    "contact_email": "dev@def001.arsociety.com", "contact_mobile": "9876501234", "city": "Pune", "state": "Maharashtra",
    "country": "India", "total_wings": 2, "total_flats": 40, "terms_accepted": True,
}


@pytest.fixture
def mailbox(monkeypatch):
    """SMTP configured; outgoing mail recorded instead of sent."""
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.test.local")
    monkeypatch.setattr(EmailService, "run_in_background", False)
    sent = []
    monkeypatch.setattr(EmailService, "_deliver", classmethod(lambda cls, to, message: sent.append({
        "to": to, "subject": message["Subject"], "body": message.get_payload()[0].get_payload()}) or True))
    return sent


def _role(db, name="Accounts Entry"):
    return db.query(Role).filter(Role.name == name, Role.society_id.is_(None)).one()


def _grants(db, role):
    perms = {p.code for p in db.query(Permission).join(RolePermission, RolePermission.permission_id == Permission.id)
             .filter(RolePermission.role_id == role.id)}
    forms = {f.code for f in db.query(Form).join(RoleForm, RoleForm.form_id == Form.id).filter(RoleForm.role_id == role.id)}
    return perms, forms


# ── The role and its screens ─────────────────────────────────────────────────

def test_a_self_registered_society_gets_the_accounts_entry_role_with_its_permission_and_screens(client, db):
    assert client.post(REGISTER_URL, json=PAYLOAD).status_code == 201
    perms, forms = _grants(db, _role(db))
    assert {"accounts_entry", "any_member"} <= perms
    assert "admin_committee" not in perms and "manager_above" not in perms        # not a manager
    assert ACCOUNTS_FORMS <= forms
    assert "payroll" not in forms and "users_roles" not in forms and "maintenance_billing" not in forms
    # an office role, not a flat dweller: none of the flat-life screens
    assert not (FLAT_FORMS & forms)
    assert {"notices", "documents", "meetings"} <= forms


def test_a_platform_created_society_gets_the_role_too(client, db):
    platform = make_user(db, "platform@defaults.test", role="Platform Admin")
    r = client.post("/api/v1/societies/register-and-initialize", headers=platform["headers"],
                    json={"name": "Platform Made Society"})
    assert r.status_code == 201, r.text
    assert "Accounts Entry" in r.json()["roles_created"]
    perms, forms = _grants(db, _role(db))
    assert "accounts_entry" in perms and ACCOUNTS_FORMS <= forms


def test_a_user_given_the_role_sees_the_accounts_screens_and_can_use_the_accounts_area(client, db):
    entry = make_user(db, "entry@defaults.test", role="Accounts Entry")
    from app.models.society import Society
    society = Society(name="Role Check Society", city="Pune", state="MH")
    db.add(society); db.commit(); db.refresh(society)
    entry["user"].society_id = society.id
    db.commit()
    mine = client.get("/api/v1/roles/forms/mine", headers=entry["headers"])
    assert mine.status_code == 200, mine.text
    codes = set(mine.json()["form_codes"])
    assert ACCOUNTS_FORMS <= codes
    assert client.get(f"/api/v1/accounts/ledgers/{society.id}", headers=entry["headers"]).status_code == 200
    assert client.post(f"/api/v1/accounts/ledgers", headers=entry["headers"], json={}).status_code == 403


def test_the_role_is_standard_so_every_society_sees_it(client, db):
    assert client.post(REGISTER_URL, json=PAYLOAD).status_code == 201
    assert _role(db).society_id is None


# ── The notice to the platform owner ─────────────────────────────────────────

def test_a_platform_admin_creating_a_society_notifies_the_owner_without_any_password(client, db, mailbox):
    platform = make_user(db, "platform2@defaults.test", role="Platform Admin")
    r = client.post("/api/v1/societies/", headers=platform["headers"],
                    json={"name": "Notified Society", "city": "Nashik", "state": "Maharashtra",
                          "contact_email": "owner@notified.test", "contact_phone": "9876512345"})
    assert r.status_code == 201, r.text
    assert len(mailbox) == 1
    mail = mailbox[0]
    assert mail["to"] == settings.ADMIN_NOTIFICATION_EMAIL == "admin@duxos.in"
    assert "Notified Society" in mail["subject"]
    for text in ("Notified Society", "Nashik", "owner@notified.test", "platform administrator", "platform2@defaults.test"):
        assert text in mail["body"], text
    assert "password" not in mail["body"].lower().replace("passwords are not emailed", "")


def test_register_and_initialize_sends_one_notice_listing_the_default_logins_but_not_their_passwords(client, db, mailbox):
    platform = make_user(db, "platform3@defaults.test", role="Platform Admin")
    r = client.post("/api/v1/societies/register-and-initialize", headers=platform["headers"],
                    json={"name": "Initialized Society"})
    assert r.status_code == 201, r.text
    assert len(mailbox) == 1                                              # one notice, not one per step
    body = mailbox[0]["body"]
    creds = r.json()["credentials"]
    assert creds
    for c in creds:
        assert c["email"] in body and c["role"] in body
        assert c["password"] not in body


def test_self_registration_still_sends_its_notice_to_the_same_address(client, db, mailbox):
    assert client.post(REGISTER_URL, json={**PAYLOAD, "society_name": "Self Notified", "society_code": "SNF001",
                                           "contact_email": "snf@snf001.arsociety.com", "contact_mobile": "9876509876"}).status_code == 201
    assert len(mailbox) == 1 and mailbox[0]["to"] == "admin@duxos.in" and "Self Notified" in mailbox[0]["subject"]


def test_nothing_is_sent_while_mail_is_not_set_up_and_the_society_is_still_created(client, db, monkeypatch):
    monkeypatch.setattr(settings, "SMTP_HOST", "")
    platform = make_user(db, "platform4@defaults.test", role="Platform Admin")
    r = client.post("/api/v1/societies/", headers=platform["headers"], json={"name": "Quiet Society"})
    assert r.status_code == 201


def test_a_mail_failure_never_stops_a_registration(client, db, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("smtp exploded")
    monkeypatch.setattr(EmailService, "send", classmethod(boom))
    platform = make_user(db, "platform5@defaults.test", role="Platform Admin")
    r = client.post("/api/v1/societies/", headers=platform["headers"], json={"name": "Survives Mail Failure"})
    assert r.status_code == 201


def test_the_notice_goes_where_the_deployment_says_and_not_at_all_when_blank(client, db, mailbox, monkeypatch):
    platform = make_user(db, "platform6@defaults.test", role="Platform Admin")
    monkeypatch.setattr(settings, "ADMIN_NOTIFICATION_EMAIL", "ops@example.test")
    client.post("/api/v1/societies/", headers=platform["headers"], json={"name": "Elsewhere Society"})
    assert [m["to"] for m in mailbox] == ["ops@example.test"]
    monkeypatch.setattr(settings, "ADMIN_NOTIFICATION_EMAIL", "")
    client.post("/api/v1/societies/", headers=platform["headers"], json={"name": "Nowhere Society"})
    assert len(mailbox) == 1
