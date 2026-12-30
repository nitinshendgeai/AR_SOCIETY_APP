"""The Accounts entry role: a person given the `accounts_entry` permission enters vouchers and may view the books, vendor
bills and the bank reconciliation, and enters the cheque and FD registers. Every voucher they enter waits for the Committee
Treasurer (or, while the society has none, the Society Admin). They cannot approve, cancel, close a year, change the chart
or settings, or record a vendor payment."""
from datetime import date
from io import BytesIO

import pytest

from app.models.permission import Permission, RolePermission
from app.models.rbac.grant_events import GrantEvent, GrantEventType
from app.models.role import Role
from tests.accounts.test_reports import _ledgers
from tests.conftest import make_society, make_user, place_in

API = "/api/v1/accounts"
TODAY = date.today().isoformat()
PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8"
       b"\xff\xff?\x00\x05\xfe\x02\xfe\xa7\x9a\xa0\xa0\x00\x00\x00\x00IEND\xaeB`\x82")


def _grant_entry(db, role_name="Accounts Entry"):
    """The standard "Accounts Entry" role gets the permission when it is created (rbac_seed); a society's own custom role
    of any other name is given it by hand, as here."""
    role = db.query(Role).filter(Role.name == role_name).one()
    perm = db.query(Permission).filter(Permission.code == "accounts_entry").one()
    if not db.query(RolePermission).filter_by(role_id=role.id, permission_id=perm.id).first():
        event = GrantEvent(event_type=GrantEventType.ORDINARY_GRANT, role_id=role.id)
        db.add(event)
        db.flush()
        db.add(RolePermission(role_id=role.id, permission_id=perm.id, originating_grant_event_id=event.id))
        db.commit()


def _team(db, tag, *, treasurer=True):
    society = make_society(db, f"Entry Society {tag}")
    team = {"society": society, "sid": str(society.id)}
    for key, role in (("admin", "Society Admin"), ("chairman", "Committee Chairman"), ("manager", "Manager"),
                      ("resident", "Resident"), ("entry", "Accounts Entry")) + ((("treasurer", "Committee Treasurer"),)
                                                                              if treasurer else ()):
        team[key] = place_in(db, make_user(db, f"{key}@{tag}.test", role=role), society)["headers"]
    _grant_entry(db)
    return team


def _entries(vtype, ledgers, amount=None):
    amount = amount or {"receipt": "700", "payment": "450", "journal": "90", "contra": "300"}[vtype]
    debit, credit = {"receipt": ("bank", "interest_sb"), "payment": ("electricity", "cash"),
                     "journal": ("electricity", "fines_penalties"), "contra": ("bank", "cash")}[vtype]
    return [{"account_id": ledgers[debit]["id"], "debit": amount}, {"account_id": ledgers[credit]["id"], "credit": amount}]


def _enter(client, team, who, vtype, ledgers, **extra):
    entries = {
        "receipt": [{"account_id": ledgers["bank"]["id"], "debit": "700"}, {"account_id": ledgers["interest_sb"]["id"], "credit": "700"}],
        "payment": [{"account_id": ledgers["electricity"]["id"], "debit": "450"}, {"account_id": ledgers["cash"]["id"], "credit": "450"}],
        "journal": [{"account_id": ledgers["electricity"]["id"], "debit": "90"}, {"account_id": ledgers["fines_penalties"]["id"], "credit": "90"}],
        "contra": [{"account_id": ledgers["bank"]["id"], "debit": "300"}, {"account_id": ledgers["cash"]["id"], "credit": "300"}],
    }[vtype]
    return client.post(f"{API}/vouchers", headers=team[who], json={
        "society_id": team["sid"], "voucher_type": vtype, "voucher_date": TODAY, "entries": entries, **extra})


def _books(client, team):
    return _ledgers(client, team["admin"], team["sid"])


def _decide(client, team, who, voucher_id, action="approve"):
    body = {"note": "ok"} if action == "approve" else {"reason": "wrong ledger"}
    return client.post(f"{API}/vouchers/{voucher_id}/{action}", headers=team[who], json=body)


# ── What he can enter ────────────────────────────────────────────────────────

@pytest.mark.parametrize("vtype", ["receipt", "payment", "journal", "contra"])
def test_every_voucher_he_enters_waits_for_the_treasurer(client, db, vtype):
    team = _team(db, f"v-{vtype}")
    ledgers = _books(client, team)
    r = _enter(client, team, "entry", vtype, ledgers)
    assert r.status_code == 201, r.text
    v = r.json()
    assert v["approval_status"] == "pending" and "Committee Treasurer" in v["approval_note"]
    # the same voucher entered by a manager keeps its usual rule (a receipt and a contra post at once)
    m = _enter(client, team, "manager", vtype, ledgers).json()
    assert m["approval_status"] == ("pending" if vtype in ("payment", "journal") else "approved")


def test_what_he_enters_is_not_in_the_books_until_approved(client, db):
    team = _team(db, "books")
    ledgers = _books(client, team)
    _enter(client, team, "entry", "receipt", ledgers)
    book = client.get(f"{API}/registers/cash-bank/{team['sid']}", headers=team["entry"]).json()
    assert book["totals"]["receipts"] == "0.00"


# ── What he can look at, and what he cannot do ───────────────────────────────

def test_he_can_view_the_books_vendor_bills_and_the_bank_reconciliation(client, db):
    team = _team(db, "view")
    sid, h = team["sid"], team["entry"]
    for path in (f"{API}/ledgers/{sid}", f"{API}/vouchers/society/{sid}", f"{API}/registers/cash-bank/{sid}",
                 f"{API}/reports/{sid}/trial-balance", f"{API}/day-book/{sid}/pdf", f"{API}/summary/{sid}",
                 f"{API}/bank-reconciliation/{sid}", f"/api/v1/vendors/society/{sid}",
                 f"/api/v1/vendors/invoices/society/{sid}"):
        assert client.get(path, headers=h).status_code == 200, path
    # a resident sees none of it
    assert client.get(f"{API}/ledgers/{sid}", headers=team["resident"]).status_code == 403
    assert client.get(f"/api/v1/vendors/invoices/society/{sid}", headers=team["resident"]).status_code == 403


def test_he_cannot_approve_cancel_close_a_year_or_change_the_chart(client, db):
    team = _team(db, "limits")
    sid, h = team["sid"], team["entry"]
    ledgers = _books(client, team)
    v = _enter(client, team, "entry", "payment", ledgers).json()["id"]
    assert _decide(client, team, "entry", v, "approve").status_code == 403
    assert _decide(client, team, "entry", v, "reject").status_code == 403
    assert client.post(f"{API}/vouchers/{v}/cancel", headers=h, json={"reason": "x"}).status_code == 403
    assert client.post(f"{API}/years/{sid}/2026-27/close", headers=h, json={"reserve_pct": "0"}).status_code == 403
    assert client.post(f"{API}/ledgers", headers=h, json={"society_id": sid, "name": "New", "group_id": ledgers["bank"]["group_id"]}
                       ).status_code == 403
    assert client.patch(f"{API}/ledgers/{ledgers['bank']['id']}", headers=h, json={"opening_balance": "1"}).status_code == 403
    assert client.post(f"{API}/vouchers/{sid}/approve-pending", headers=h, json={}).status_code == 403
    # and nothing outside accounts opens for him
    assert client.get(f"/api/v1/billing/maintenance-settings/{sid}", headers=h).status_code == 403
    assert client.put(f"/api/v1/billing/maintenance-settings/{sid}", headers=h, json={"round_up_step": 50}).status_code == 403


def test_he_cannot_record_a_vendor_payment(client, db):
    team = _team(db, "vendorpay")
    h = team["entry"]
    fake = "00000000-0000-0000-0000-000000000001"
    r = client.post(f"/api/v1/vendors/invoices/{fake}/payments", headers=h, json={})
    assert r.status_code == 403
    assert client.post("/api/v1/vendors/invoices", headers=h, json={}).status_code == 403
    assert client.post(f"{API}/bank-reconciliation/{team['sid']}/auto-match", headers=h, json={}).status_code == 403


# ── The Treasurer decides ────────────────────────────────────────────────────

def test_only_the_treasurer_approves_while_there_is_one(client, db):
    team = _team(db, "tre")
    ledgers = _books(client, team)
    v = _enter(client, team, "entry", "payment", ledgers).json()["id"]
    for who in ("admin", "chairman"):
        r = _decide(client, team, who, v)
        assert r.status_code == 403 and "Committee Treasurer" in r.json()["detail"], who
    waiting = {p["id"]: p for p in client.get(f"{API}/vouchers/{team['sid']}/pending-approvals", headers=team["admin"]).json()}
    assert waiting[v]["needs_treasurer"] is True and waiting[v]["can_approve"] is False
    mine = {p["id"]: p for p in client.get(f"{API}/vouchers/{team['sid']}/pending-approvals", headers=team["treasurer"]).json()}
    assert mine[v]["can_approve"] is True and mine[v]["needs_treasurer"] is True
    done = _decide(client, team, "treasurer", v)
    assert done.status_code == 200 and done.json()["approval_status"] == "approved"


def test_only_the_treasurer_rejects_too(client, db):
    team = _team(db, "rej")
    v = _enter(client, team, "entry", "journal", _books(client, team)).json()["id"]
    assert _decide(client, team, "chairman", v, "reject").status_code == 403
    r = _decide(client, team, "treasurer", v, "reject")
    assert r.status_code == 200 and r.json()["approval_status"] == "rejected"


def test_approving_all_waiting_payments_leaves_his_to_the_treasurer(client, db):
    team = _team(db, "bulk")
    ledgers = _books(client, team)
    mine = _enter(client, team, "entry", "payment", ledgers).json()["id"]
    other = _enter(client, team, "manager", "payment", ledgers).json()["id"]
    done = client.post(f"{API}/vouchers/{team['sid']}/approve-pending", headers=team["admin"], json={}).json()
    assert done["approved"] == 1                                                    # the manager's, not his
    states = {v["id"]: v["approval_status"] for v in client.get(f"{API}/vouchers/society/{team['sid']}", headers=team["admin"]).json()}
    assert states[mine] == "pending" and states[other] == "approved"
    assert client.post(f"{API}/vouchers/{team['sid']}/approve-pending", headers=team["treasurer"], json={}).json()["approved"] == 1


def test_the_admin_decides_when_the_society_has_no_treasurer(client, db):
    team = _team(db, "none", treasurer=False)
    v = _enter(client, team, "entry", "payment", _books(client, team)).json()["id"]
    assert _decide(client, team, "chairman", v).status_code == 403              # still not any committee member
    r = _decide(client, team, "admin", v)
    assert r.status_code == 200 and r.json()["approval_status"] == "approved"


def test_a_manager_or_committee_members_own_vouchers_are_unchanged(client, db):
    team = _team(db, "plain")
    v = _enter(client, team, "manager", "payment", _books(client, team)).json()["id"]
    r = _decide(client, team, "chairman", v)                                    # any committee member, as before
    assert r.status_code == 200


# ── Correcting his own entries ───────────────────────────────────────────────

def _put(client, team, who, vid, ledgers, amount="525", vtype="payment"):
    return client.put(f"{API}/vouchers/{vid}", headers=team[who], json={
        "voucher_date": TODAY, "reason": "wrong amount", "entries": _entries(vtype, ledgers, amount)})


def test_he_corrects_only_his_own_entries_until_they_are_approved(client, db):
    team = _team(db, "edit")
    ledgers = _books(client, team)
    mine = _enter(client, team, "entry", "payment", ledgers).json()["id"]
    theirs = _enter(client, team, "manager", "payment", ledgers).json()["id"]
    ok = _put(client, team, "entry", mine, ledgers)
    assert ok.status_code == 200 and ok.json()["approval_status"] == "pending" and ok.json()["amount"] == "525.00"
    assert _put(client, team, "entry", theirs, ledgers).status_code == 403          # not his
    _decide(client, team, "treasurer", mine)
    assert _put(client, team, "entry", mine, ledgers).status_code == 403            # approved: no longer his to change


def test_a_rejected_entry_goes_back_to_the_treasurer_when_he_corrects_it(client, db):
    team = _team(db, "resub")
    ledgers = _books(client, team)
    v = _enter(client, team, "entry", "receipt", ledgers).json()["id"]
    assert _decide(client, team, "treasurer", v, "reject").status_code == 200
    r = _put(client, team, "entry", v, ledgers, amount="710", vtype="receipt")
    assert r.status_code == 200, r.text
    assert r.json()["approval_status"] == "pending" and r.json()["amount"] == "710.00"
    assert _decide(client, team, "treasurer", v).json()["approval_status"] == "approved"


def test_he_files_documents_on_his_own_pending_entries_only(client, db):
    team = _team(db, "docs")
    ledgers = _books(client, team)
    mine = _enter(client, team, "entry", "payment", ledgers).json()["id"]
    theirs = _enter(client, team, "manager", "payment", ledgers).json()["id"]
    files = lambda: {"file": ("bill.png", BytesIO(PNG), "image/png")}
    ok = client.post(f"{API}/vouchers/{mine}/documents", headers=team["entry"], files=files())
    assert ok.status_code == 201, ok.text
    assert client.post(f"{API}/vouchers/{theirs}/documents", headers=team["entry"], files=files()).status_code == 403
    _decide(client, team, "treasurer", mine)
    assert client.post(f"{API}/vouchers/{mine}/documents", headers=team["entry"], files=files()).status_code == 403
    assert client.delete(f"{API}/voucher-documents/{ok.json()['id']}", headers=team["entry"]).status_code == 403


# ── The cheque and FD registers ──────────────────────────────────────────────

def test_he_enters_the_fd_and_cheque_registers_but_a_resident_cannot(client, db):
    team = _team(db, "regs")
    sid = team["sid"]
    fd = {"bank_name": "Cosmos Bank", "branch": "Kothrud", "fd_number": "FD-1", "purpose": "Sinking fund", "principal": "100000",
          "rate_pct": "7", "interest_payout": "cumulative", "compounding": "quarterly",
          "start_date": "2026-01-01", "maturity_date": "2027-12-31"}
    assert client.post("/api/v1/fixed-deposits", headers=team["entry"], json=fd).status_code == 201
    assert client.get(f"/api/v1/fixed-deposits/society/{sid}", headers=team["entry"]).status_code == 200
    assert client.get(f"/api/v1/fixed-deposits/society/{sid}", headers=team["resident"]).status_code == 403
    assert client.get(f"/api/v1/cheques/society/{sid}", headers=team["entry"]).status_code in (200, 404, 422)
    assert client.get(f"/api/v1/cheques/society/{sid}", headers=team["resident"]).status_code == 403


# ── The permission itself ────────────────────────────────────────────────────

def test_the_permission_is_listed_and_only_the_accounts_entry_role_has_it_by_default(client, db):
    team = _team(db, "perm")
    listed = {p["code"]: p for p in client.get("/api/v1/roles/permissions", headers=team["admin"]).json()}
    assert "accounts_entry" in listed and listed["accounts_entry"]["name"] == "Accounts data entry"
    from app.core.rbac_seed import default_role_permission_codes
    holders = [role for role, codes in default_role_permission_codes().items() if "accounts_entry" in codes]
    assert holders == ["Accounts Entry"]


def test_a_societys_own_role_can_be_given_the_permission_too(client, db):
    """A society that built its own role (any name) gets the same behaviour by ticking the permission."""
    team = _team(db, "custom")
    own = place_in(db, make_user(db, "own@custom.test", role="Bookkeeper"), team["society"])["headers"]
    _grant_entry(db, "Bookkeeper")
    ledgers = _books(client, team)
    r = client.post(f"{API}/vouchers", headers=own, json={
        "society_id": team["sid"], "voucher_type": "receipt", "voucher_date": TODAY, "entries": _entries("receipt", ledgers)})
    assert r.status_code == 201 and r.json()["approval_status"] == "pending"


def test_the_voucher_says_what_this_person_may_do_with_it(client, db):
    team = _team(db, "youcan")
    ledgers = _books(client, team)
    mine = _enter(client, team, "entry", "payment", ledgers).json()
    assert mine["you_can_edit"] is True and mine["you_can_cancel"] is False
    theirs = _enter(client, team, "manager", "payment", ledgers).json()
    seen = client.get(f"{API}/vouchers/{theirs['id']}", headers=team["entry"]).json()
    assert seen["you_can_edit"] is False and seen["you_can_cancel"] is False
    as_manager = client.get(f"{API}/vouchers/{theirs['id']}", headers=team["manager"]).json()
    assert as_manager["you_can_edit"] is True and as_manager["you_can_cancel"] is True
    _decide(client, team, "treasurer", mine["id"])
    approved = client.get(f"{API}/vouchers/{mine['id']}", headers=team["entry"]).json()
    assert approved["you_can_edit"] is False                                         # no longer his to change


def test_the_voucher_is_marked_as_waiting_for_the_treasurer(client, db):
    team = _team(db, "mark")
    ledgers = _books(client, team)
    mine = _enter(client, team, "entry", "receipt", ledgers).json()
    assert mine["needs_treasurer"] is True
    plain = _enter(client, team, "manager", "receipt", ledgers).json()
    assert plain["needs_treasurer"] is False
