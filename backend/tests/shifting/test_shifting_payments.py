"""Stage 2: collecting an approved request, its voucher and receipt, cancellation and the Treasurer's approval."""
import re
import uuid
from datetime import date, timedelta
from decimal import Decimal

from app.models.audit_log import AuditLog
from app.models.permission import Permission, RolePermission
from app.models.rbac.grant_events import GrantEvent, GrantEventType
from app.models.role import Role
from app.modules.accounts.models.accounts import Voucher
from app.modules.accounts.services.postings import AccountPostings
from app.modules.shifting.models.shifting import ShiftingPayment
from app.modules.shifting.services.receipt import shifting_receipt_pdf
from tests.accounts.test_accounts import API as ACCOUNTS
from tests.shifting.helpers import API, act, approved, ask, configure, login, pay, rig


def _text(pdf):
    return "|".join(r.decode("latin1").replace("\\(", "(").replace("\\)", ")") for r in re.findall(rb"\((.*?)\) Tj", pdf))


def _receipt_text(db, payment_id):
    return _text(shifting_receipt_pdf(db, db.get(ShiftingPayment, uuid.UUID(payment_id)), compress=False))


def _vouchers(db, payment_id):
    return db.query(Voucher).filter(Voucher.source_id == uuid.UUID(payment_id)).all()


def _set_up(client, db, code):
    r = rig(client, db, code)
    configure(client, r)
    return r


def _entry_person(db, r, code):
    """An Accounts Entry login that has been given the permission to collect."""
    person = login(db, r["society"], "Accounts Entry", f"{code}-entry@t.com")
    role = db.query(Role).filter(Role.name == "Accounts Entry").one()
    permission = db.query(Permission).filter(Permission.code == "shifting_collect").one()
    event = GrantEvent(event_type=GrantEventType.ORDINARY_GRANT, role_id=role.id)
    db.add(event)
    db.flush()
    db.add(RolePermission(role_id=role.id, permission_id=permission.id, originating_grant_event_id=event.id))
    db.commit()
    db.refresh(person["user"])
    r["entry"] = person


def test_outward_then_inward_make_two_receipts_and_post_to_their_own_ledgers(client, db):
    r = _set_up(client, db, "p1")
    out = pay(client, r, approved(client, r))
    back = pay(client, r, approved(client, r, kind="inward"), payment_mode="upi", transaction_ref="UPI123")
    assert out["status"] == back["status"] == "paid"
    first, second = out["payments"][0], back["payments"][0]
    assert first["receipt_number"].endswith("-00001") and second["receipt_number"].endswith("-00002")
    assert first["receipt_status"] == "issued" and first["posting_status"] == "posted"
    ledgers = {}
    for payment in (first, second):
        (v,) = _vouchers(db, payment["id"])
        assert v.voucher_type == "receipt" and v.reference == payment["receipt_number"]
        assert all(e.flat_id is None for e in v.entries)                # the society's income, not member's dues
        debit, credit = v.entries
        assert debit.account.is_cash_or_bank and debit.debit == Decimal("5000") and credit.credit == Decimal("5000")
        ledgers[credit.account.name] = credit.account.group.name
    assert ledgers == {"Outward Shifting Charges": "Shifting Charges Received",
                       "Inward Shifting Charges": "Shifting Charges Received"}
    assert sum(Decimal(x["payments"][0]["amount"]) for x in (out, back)) == 10000
    assert db.query(AuditLog).filter(AuditLog.entity_id == first["id"]).count() == 1


def test_what_collection_refuses(client, db):
    r = _set_up(client, db, "p2")
    waiting = ask(client, r, who="owner")
    pay(client, r, waiting, expect=409)
    req = act(client, r, waiting, "approve", "admin")
    assert req["can_collect"] is True                                    # as the admin who approved it sees it
    for who in ("owner", "secretary", "member"):
        pay(client, r, req, who=who, expect=403)
    pay(client, r, req, amount="4000", expect=422)
    pay(client, r, req, payment_mode="upi", expect=422)
    pay(client, r, req, payment_date=str(date.today() + timedelta(days=2)), expect=422)
    pay(client, r, req)
    pay(client, r, req, expect=409)
    assert db.query(ShiftingPayment).filter_by(society_id=r["society"].id).count() == 1


def test_the_receipt_says_who_what_and_how_and_reprinting_posts_nothing(client, db):
    r = _set_up(client, db, "p3")
    p = pay(client, r, approved(client, r), payment_mode="cheque", transaction_ref="004512")["payments"][0]
    text = _receipt_text(db, p["id"])
    for needle in (p["receipt_number"], "SHIFTING CHARGES RECEIPT", "owner p3", "Tenant: Asha Tenant",
                   "OUTWARD SHIFTING CHARGES - Request No. SHF/", "004512", "Rs. 5,000", "Received by:",
                   "Tower A 101", "Subject to"):
        assert needle in text, needle
    assert "PENDING" not in text and "CANCELLED" not in text
    before = db.query(Voucher).count()
    for url in (f"{API}/payments/{p['id']}/receipt.pdf", f"/api/v1/billing/receipts/{p['receipt_number']}/pdf"):
        for who in ("owner", "co_owner", "manager"):
            res = client.get(url, headers=r[who]["headers"])
            assert res.status_code == 200 and res.content.startswith(b"%PDF"), (url, who, res.text)
        assert client.get(url, headers=r["family"]["headers"]).status_code == 404
    assert db.query(Voucher).count() == before
    other = _set_up(client, db, "p3b")
    url = f"{API}/payments/{p['id']}/receipt.pdf"
    assert client.get(url, headers=other["manager"]["headers"]).status_code == 404
    assert client.get(f"/api/v1/billing/receipts/{p['receipt_number']}/pdf",
                      headers=other["manager"]["headers"]).status_code == 404


def test_cancelling_reverses_and_the_request_can_be_collected_again(client, db):
    r = _set_up(client, db, "p4")
    done = pay(client, r, approved(client, r))
    p = done["payments"][0]
    url = f"{API}/payments/{p['id']}/cancel"
    assert client.post(url, headers=r["manager"]["headers"], json={"reason": "x"}).status_code == 403
    res = client.post(url, headers=r["admin"]["headers"], json={"reason": "Cheque returned"})
    assert res.status_code == 200, res.text
    back = res.json()
    assert back["status"] == "approved"
    assert back["payments"][0]["receipt_status"] == "cancelled" and back["payments"][0]["posting_status"] == "cancelled"
    (v,) = _vouchers(db, p["id"])
    assert v.is_cancelled
    assert "CANCELLED" in _receipt_text(db, p["id"]) and "Cheque returned" in _receipt_text(db, p["id"])
    assert client.post(url, headers=r["admin"]["headers"], json={"reason": "again"}).status_code == 409
    next_tenant = ask(client, r, who="owner")                       # the bounced one does not block the next change
    assert next_tenant["status"] == "submitted"
    again = pay(client, r, back)
    assert [x["receipt_status"] for x in again["payments"]] == ["cancelled", "issued"]
    assert again["payments"][1]["receipt_number"] != p["receipt_number"]


def test_an_accounts_entry_receipt_waits_for_the_treasurer(client, db):
    r = _set_up(client, db, "p5")
    treasurer = login(db, r["society"], "Committee Treasurer", "p5-tre@t.com")
    _entry_person(db, r, "p5")
    done = pay(client, r, approved(client, r), who="entry")
    p = done["payments"][0]
    assert p["receipt_status"] == "issued"
    assert p["posting_status"] == "pending_verification" and p["posting_status_label"] == "Pending verification"
    assert "PENDING VERIFICATION" in _receipt_text(db, p["id"])
    (v,) = _vouchers(db, p["id"])
    assert v.approval_status == "pending"
    # it is not "unposted": neither the count nor a sync makes a second voucher
    postings = AccountPostings(db)
    assert postings.pending_count(r["society"].id) == 0 and postings.pending_documents(r["society"].id) == []
    assert postings.sync_society(r["society"].id)["receipts"] == 0
    assert len(_vouchers(db, p["id"])) == 1
    approve = f"{ACCOUNTS}/vouchers/{v.id}/approve"
    assert client.post(approve, headers=r["admin"]["headers"], json={}).status_code == 403
    ok = client.post(approve, headers=treasurer["headers"], json={})
    assert ok.status_code == 200, ok.text
    got = client.get(f"{API}/requests/{done['id']}", headers=r["manager"]["headers"]).json()
    assert got["payments"][0]["posting_status"] == "posted"
    assert "PENDING" not in _receipt_text(db, p["id"])


def test_a_rejected_entry_is_marked_and_the_receipt_can_be_cancelled(client, db):
    r = _set_up(client, db, "p6")
    treasurer = login(db, r["society"], "Committee Treasurer", "p6-tre@t.com")
    _entry_person(db, r, "p6")
    done = pay(client, r, approved(client, r), who="entry")
    p = done["payments"][0]
    (v,) = _vouchers(db, p["id"])
    res = client.post(f"{ACCOUNTS}/vouchers/{v.id}/reject", headers=treasurer["headers"], json={"reason": "Not received"})
    assert res.status_code == 200, res.text
    got = client.get(f"{API}/requests/{done['id']}", headers=r["manager"]["headers"]).json()
    assert got["payments"][0]["posting_status"] == "rejected" and got["payments"][0]["receipt_status"] == "issued"
    assert "NOT POSTED" in _receipt_text(db, p["id"])
    assert AccountPostings(db).sync_society(r["society"].id)["receipts"] == 0
    back = client.post(f"{API}/payments/{p['id']}/cancel", headers=r["admin"]["headers"], json={"reason": "Not received"})
    assert back.status_code == 200 and back.json()["status"] == "approved", back.text
    db.refresh(v)
    assert v.is_cancelled


def test_a_posted_voucher_of_a_receipt_cannot_be_edited_or_cancelled_from_accounts(client, db):
    r = _set_up(client, db, "p7")
    p = pay(client, r, approved(client, r))["payments"][0]
    (v,) = _vouchers(db, p["id"])
    res = client.post(f"{ACCOUNTS}/vouchers/{v.id}/cancel", headers=r["admin"]["headers"], json={"reason": "Wrong"})
    assert res.status_code == 409, res.text


def test_cancelling_after_the_year_is_closed_reverses_in_the_open_year(client, db):
    r = _set_up(client, db, "p8")
    today = date.today()
    start = today.year if today.month >= 4 else today.year - 1
    then, fy = date(start, 3, 15), f"{start - 1}-{str(start)[2:]}"
    p = pay(client, r, approved(client, r), payment_date=str(then))["payments"][0]
    closed = client.post(f"{ACCOUNTS}/years/{r['sid']}/{fy}/close", headers=r["admin"]["headers"], json={})
    assert closed.status_code in (200, 201), closed.text
    res = client.post(f"{API}/payments/{p['id']}/cancel", headers=r["admin"]["headers"], json={"reason": "Returned"})
    assert res.status_code == 200, res.text
    assert res.json()["payments"][0]["posting_status"] == "reversed"
    original, = _vouchers(db, p["id"])
    assert original.reversed_at is not None and not original.is_cancelled
    mirror = db.query(Voucher).filter(Voucher.reversal_of_id == original.id).one()
    assert mirror.voucher_date > then and mirror.amount == Decimal("5000")
    # a receipt dated in the closed year posts on the first open day
    late = pay(client, r, approved(client, r, kind="inward"), payment_date=str(then))["payments"][0]
    (v,) = _vouchers(db, late["id"])
    assert v.voucher_date == date(start, 4, 1) and late["payment_date"] == str(then)
