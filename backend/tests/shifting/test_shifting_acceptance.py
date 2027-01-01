"""Stage 5 acceptance: the 23 agreed scenarios from end to end, bank reconciliation of shifting receipts, who may call
each endpoint, and nothing crossing between societies."""
import io
import uuid
from datetime import date, timedelta
from decimal import Decimal

from app.models.audit_log import AuditLog
from app.models.resident import Resident, ResidentType
from app.models.tenant import Tenant
from app.modules.accounts.models.accounts import Voucher
from app.modules.billing.models.billing import FlatCharge
from app.modules.shifting.models.shifting import ShiftingPayment, ShiftingRequest
from tests.accounts.test_accounts import API as ACCOUNTS, _ledgers
from tests.shifting.helpers import API, act, approved, ask, billed, configure, login, pay, rig
from tests.shifting.test_shifting_payments import _entry_person

TODAY = date.today()


def _set_up(client, db, code):
    r = rig(client, db, code)
    configure(client, r)
    r["treasurer"] = login(db, r["society"], "Committee Treasurer", f"{code}-tre@t.com")
    r["chairman"] = login(db, r["society"], "Committee Chairman", f"{code}-cha@t.com")
    return r


def _register(client, r, who="admin", **params):
    res = client.get(f"{API}/register/{r['sid']}", headers=r[who]["headers"], params=params)
    assert res.status_code == 200, res.text
    return res


def _balances(client, r):
    return {c["ledger"]: (Decimal(c["books"]), Decimal(c["difference"])) for c in _register(client, r).json()["checks"]}


def _counts(db, society_id):
    return (db.query(ShiftingRequest).filter_by(society_id=society_id).count(),
            db.query(ShiftingPayment).filter_by(society_id=society_id).count(),
            db.query(Voucher).filter_by(society_id=society_id).count(),
            db.query(FlatCharge).filter_by(society_id=society_id).count())


def test_scenarios_1_to_18_and_20_21(client, db):
    r = _set_up(client, db, "a1")
    # 1-6: outward
    out = ask(client, r, who="owner", kind="outward")
    assert Decimal(out["amount"]) == 5000                                                   # 2
    out = act(client, r, out, "approve", "admin")                                            # 3
    assert out["status"] == "approved"
    out = pay(client, r, out)                                                                # 4
    first = out["payments"][0]
    pdf = client.get(f"{API}/payments/{first['id']}/receipt.pdf", headers=r["manager"]["headers"])
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")                        # 6
    # 16: nothing can be asked or collected twice
    again = client.post(f"{API}/requests/{out['id']}/payment", headers=r["manager"]["headers"], json={
        "payment_date": str(TODAY), "payment_mode": "cash", "amount": "5000"})
    assert again.status_code == 409
    # 7-10: inward, same flat
    back = ask(client, r, who="owner", kind="inward")
    ask(client, r, who="owner", kind="inward", expect=409)                                   # 16
    assert Decimal(back["amount"]) == 5000
    back = pay(client, r, act(client, r, back, "approve", "chairman"), payment_mode="cheque", transaction_ref="000123",
               bank_name="Test Bank")
    second = back["payments"][0]
    # 5, 10, 11, 12
    assert first["receipt_number"] != second["receipt_number"]
    books = _balances(client, r)
    assert books == {"Outward Shifting Charges": (Decimal("5000"), Decimal("0")),
                     "Inward Shifting Charges": (Decimal("5000"), Decimal("0"))}
    report = _register(client, r).json()
    totals = {t["label"]: t["value"] for t in report["totals"]}
    assert Decimal(totals["Collected Rs."]) == 10000
    # 13, 14
    for view in ("flat", "ledger", "date"):
        rows = _register(client, r, view=view).json()["rows"]
        numbers = " ".join(str(x.get("receipt_no", "")) for x in rows)
        assert first["receipt_number"] in numbers and second["receipt_number"] in numbers, view
    # 15
    starts = {"pdf": b"%PDF", "xlsx": b"PK", "csv": None}
    for view in ("date", "flat", "ledger"):
        for fmt, magic in starts.items():
            got = _register(client, r, view=view, format=fmt).content
            assert got and (magic is None or got.startswith(magic)), (view, fmt)
    # 17: reprinting, from either address, posts nothing
    before = _counts(db, r["society"].id)
    for _ in range(3):
        assert client.get(f"{API}/payments/{first['id']}/receipt.pdf", headers=r["owner"]["headers"]).status_code == 200
        assert client.get(f"/api/v1/billing/receipts/{first['receipt_number']}/pdf",
                          headers=r["manager"]["headers"]).status_code == 200
    assert _counts(db, r["society"].id) == before
    # 18
    res = client.post(f"{API}/payments/{second['id']}/cancel", headers=r["admin"]["headers"],
                      json={"reason": "Cheque returned"})
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "approved"
    books = _balances(client, r)
    assert books["Inward Shifting Charges"] == (Decimal("0"), Decimal("0"))
    assert books["Outward Shifting Charges"] == (Decimal("5000"), Decimal("0"))
    redone = pay(client, r, res.json())
    assert redone["payments"][-1]["receipt_number"] not in (first["receipt_number"], second["receipt_number"])
    assert _balances(client, r)["Inward Shifting Charges"] == (Decimal("5000"), Decimal("0"))
    # 20: create, approve, collect and cancel all leave a named record
    ids = [out["id"], back["id"], first["id"], second["id"]]
    logs = db.query(AuditLog).filter(AuditLog.entity_id.in_(ids)).all()
    assert all(x.user_id for x in logs)
    per = {i: sorted(x.action.value.lower() for x in logs if x.entity_id == i) for i in ids}
    assert per[back["id"]] == ["approve", "create"]
    assert per[second["id"]] == ["create", "update"] and per[first["id"]] == ["create"]
    # 21: every live receipt has one live voucher of its own amount
    for p in db.query(ShiftingPayment).filter_by(society_id=r["society"].id):
        vouchers = db.query(Voucher).filter_by(source_id=p.id, is_cancelled=False).all()
        assert len(vouchers) == (0 if p.cancelled_at else 1)
        assert all(sum(e.debit for e in v.entries) == p.amount == sum(e.credit for e in v.entries) for v in vouchers)


def test_scenario_22_each_tenant_change_is_its_own_request(client, db):
    r = _set_up(client, db, "a2")
    numbers, receipts = set(), set()
    for name in ("First Tenant", "Second Tenant", "Third Tenant"):
        for kind in ("inward", "outward"):
            done = pay(client, r, approved(client, r, kind=kind, tenant_name=name))
            assert done["tenant_name"] == name
            numbers.add(done["request_number"])
            receipts.add(done["payments"][0]["receipt_number"])
    assert len(numbers) == len(receipts) == 6
    totals = {t["label"]: t["value"] for t in _register(client, r, tenant="Second").json()["totals"]}
    assert Decimal(totals["Collected Rs."]) == 10000
    assert all(difference == 0 for _, difference in _balances(client, r).values())


def test_scenario_23_a_continuing_tenancy_makes_no_charge(client, db):
    r = _set_up(client, db, "a3")
    tenant = Tenant(flat_id=r["flat1"].id, full_name="Staying Tenant", phone="9000000001", is_active=True,
                    agreement_start_date=TODAY - timedelta(days=300), agreement_end_date=TODAY + timedelta(days=30))
    db.add(tenant)
    db.commit()
    moved = client.post("/api/v1/occupancy/tenant/move-in", headers=r["admin"]["headers"], json={
        "flat_id": str(r["flat1"].id), "tenant_id": str(tenant.id), "move_in_date": str(TODAY - timedelta(days=300))})
    assert moved.status_code == 200, moved.text
    before = _counts(db, r["society"].id)
    renewed = client.post(f"/api/v1/tenants/{tenant.id}/renew-agreement", headers=r["admin"]["headers"], json={
        "start_date": str(TODAY + timedelta(days=31)), "end_date": str(TODAY + timedelta(days=360))})
    assert renewed.status_code == 201, renewed.text
    edited = client.patch(f"/api/v1/tenants/{tenant.id}", headers=r["admin"]["headers"], json={"phone": "9000000002"})
    assert edited.status_code == 200, edited.text
    assert _counts(db, r["society"].id) == before
    got = client.get(f"{API}/flats/{r['flat1'].id}/unpaid", headers=r["admin"]["headers"]).json()
    assert got["count"] == 0


# ── Bank reconciliation ──────────────────────────────────────────────────────

def _bank(client, r):
    return _ledgers(client, r["manager"]["headers"], r["sid"])["bank"]["id"]


def _brs(client, r, bank):
    res = client.get(f"{ACCOUNTS}/bank-reconciliation/{r['sid']}", headers=r["admin"]["headers"],
                     params={"as_on": str(TODAY), "account_id": bank})
    assert res.status_code == 200, res.text
    return res.json()


def _import(client, r, bank, csv):
    res = client.post(f"/api/v1/billing/bank-reconciliation/society/{r['sid']}/import",
                      headers=r["admin"]["headers"], params={"include_debits": "true", "bank_account_id": bank},
                      files={"statement": ("s.csv", io.BytesIO(csv.encode()), "text/csv")})
    assert res.status_code == 201, res.text


def _auto(client, r, bank):
    res = client.post(f"{ACCOUNTS}/bank-reconciliation/{r['sid']}/auto-match", headers=r["admin"]["headers"],
                      params={"account_id": bank})
    assert res.status_code == 200, res.text
    return res.json()


def test_a_bank_receipt_reconciles_and_cancelling_it_frees_the_statement_row(client, db):
    r = _set_up(client, db, "a4")
    bank = _bank(client, r)
    cash = pay(client, r, approved(client, r))["payments"][0]
    upi = pay(client, r, approved(client, r, kind="inward"), payment_mode="upi", transaction_ref="UTR778899001",
              cash_bank_account_id=bank)
    receipt = upi["payments"][0]
    waiting = _brs(client, r, bank)["deposits_not_cleared"]
    assert [Decimal(x["amount"]) for x in waiting] == [5000]             # the cash receipt is not a bank line
    assert cash["receipt_number"] != receipt["receipt_number"]
    _import(client, r, bank, f"Date,Description,Amount\n{TODAY},UPI CR UTR778899001 RESIDENT,5000.00\n")
    assert _auto(client, r, bank)["matched"] == 1
    assert _brs(client, r, bank)["deposits_not_cleared"] == []
    res = client.post(f"{API}/payments/{receipt['id']}/cancel", headers=r["admin"]["headers"],
                      json={"reason": "Entered against the wrong flat"})
    assert res.status_code == 200, res.text
    after = _brs(client, r, bank)
    assert after["deposits_not_cleared"] == [] and after["unmatched_statement_rows"] == 1
    # collected again, the same statement row matches the new receipt
    pay(client, r, res.json(), payment_mode="upi", transaction_ref="UTR778899001", cash_bank_account_id=bank)
    assert _auto(client, r, bank)["matched"] == 1
    assert _brs(client, r, bank)["unmatched_statement_rows"] == 0


def test_a_collection_account_must_be_this_societys_cash_or_bank(client, db):
    r, other = _set_up(client, db, "a5"), _set_up(client, db, "a5x")
    req = approved(client, r)
    body = {"payment_date": str(TODAY), "payment_mode": "upi", "transaction_ref": "U1", "amount": "5000"}
    mine = _ledgers(client, r["manager"]["headers"], r["sid"])
    for account in (_bank(client, other), mine["misc_income"]["id"]):
        res = client.post(f"{API}/requests/{req['id']}/payment", headers=r["manager"]["headers"],
                          json={**body, "cash_bank_account_id": account})
        assert res.status_code in (404, 422), res.text
    assert db.query(ShiftingPayment).filter_by(society_id=r["society"].id).count() == 0


# ── Who may call what ────────────────────────────────────────────────────────

def test_permissions_of_every_role(client, db):
    r = _set_up(client, db, "a6")
    for role, key in (("Accounts Entry", "entry"), ("Security Staff", "guard"), ("Tenant", "tenant"),
                      ("Resident", "outsider")):
        r[key] = login(db, r["society"], role, f"a6-{key}@t.com")
    done = pay(client, r, approved(client, r))
    req, payment = done["id"], done["payments"][0]["id"]
    waiting = ask(client, r, kind="inward")["id"]
    office = {"admin", "chairman", "secretary", "treasurer", "member", "manager"}
    calls = {
        # name: (method, path, body, roles that get past the permission check)
        "register": ("get", f"/register/{r['sid']}", None, office),
        "billed list": ("get", f"/billed/{r['sid']}", None, office),
        "save settings": ("put", f"/settings/{r['sid']}", {},
                          {"admin", "chairman", "secretary", "treasurer", "member"}),
        "approve": ("post", f"/requests/{waiting}/approve", {}, {"admin", "chairman", "secretary", "treasurer"}),
        "collect": ("post", f"/requests/{req}/payment",
                    {"payment_date": str(TODAY), "payment_mode": "cash", "amount": "5000"},
                    {"admin", "treasurer", "manager"}),
        "cancel receipt": ("post", f"/payments/{payment}/cancel", {"reason": "x"},
                           {"admin", "chairman", "secretary", "treasurer", "member"}),
        "read a request": ("get", f"/requests/{req}", None, office | {"owner", "co_owner"}),
        "receipt": ("get", f"/payments/{payment}/receipt.pdf", None, office | {"owner", "co_owner"}),
    }
    # refusals first, so that an allowed call cannot change what a later refusal sees
    people = ("entry", "guard", "tenant", "family", "outsider", "owner", "co_owner", "member", "secretary", "manager",
              "chairman", "treasurer", "admin")
    wrong = []
    for name, (method, path, body, allowed) in calls.items():
        kwargs = {} if body is None else {"json": body}
        unsigned = client.request(method.upper(), f"{API}{path}", **kwargs).status_code
        if unsigned not in (401, 403):
            wrong.append((name, "signed out", unsigned))
        for who in people:
            if who in allowed:
                continue
            code = client.request(method.upper(), f"{API}{path}", headers=r[who]["headers"], **kwargs).status_code
            if code not in (403, 404):
                wrong.append((name, who, code))
    for name in ("register", "billed list", "read a request", "receipt", "save settings"):
        method, path, body, allowed = calls[name]
        kwargs = {} if body is None else {"json": body}
        for who in sorted(allowed):
            code = client.request(method.upper(), f"{API}{path}", headers=r[who]["headers"], **kwargs).status_code
            if code in (401, 403):
                wrong.append((name, who, code, "should be allowed"))
    # the warning's address answers anyone signed in, but tells only the office and the flat's owners anything
    for who in people:
        got = client.get(f"{API}/flats/{r['flat1'].id}/unpaid", headers=r[who]["headers"]).json()
        if got["count"] != (1 if who in office | {"owner", "co_owner"} else 0):
            wrong.append(("unpaid", who, got))
    assert wrong == [], "\n".join(map(str, wrong))


def test_nothing_is_read_or_changed_from_another_society(client, db):
    a, b = _set_up(client, db, "a7"), _set_up(client, db, "a7x")
    done = pay(client, a, approved(client, a))
    waiting = ask(client, a, kind="inward")
    doc = client.post(f"{API}/requests/{waiting['id']}/documents", headers=a["manager"]["headers"],
                      files={"file": ("d.pdf", io.BytesIO(b"%PDF-1.4 x"), "application/pdf")})
    assert doc.status_code == 201, doc.text
    document = doc.json()["id"]
    _, line = billed(db, a, flat="flat2")
    payment, number = done["payments"][0]["id"], done["payments"][0]["receipt_number"]
    rid, wid = done["id"], waiting["id"]
    pay_body = {"payment_date": str(TODAY), "payment_mode": "cash", "amount": "5000"}
    calls = [
        ("get", f"/settings/{a['sid']}", None), ("put", f"/settings/{a['sid']}", {}),
        ("get", f"/requests/society/{a['sid']}", None), ("get", f"/requests/{rid}", None),
        ("patch", f"/requests/{wid}", {"remarks": "x"}), ("post", f"/requests/{wid}/approve", {}),
        ("post", f"/requests/{wid}/reject", {"reason": "abc"}), ("post", f"/requests/{wid}/withdraw", {"reason": "abc"}),
        ("get", f"/documents/{document}", None), ("post", f"/requests/{wid}/payment", pay_body),
        ("post", f"/payments/{payment}/cancel", {"reason": "abc"}), ("get", f"/payments/{payment}/receipt.pdf", None),
        ("get", f"/requests/{wid}/billed", None),
        ("post", f"/requests/{wid}/billed/link", {"line_item_id": str(line.id)}),
        ("post", f"/requests/{wid}/billed/dismiss", {"line_item_id": str(line.id), "reason": "abc"}),
        ("post", f"/requests/{wid}/billed/close", {"note": "abc"}),
        ("post", f"/requests/{wid}/billed/reopen", {"reason": "abc"}),
        ("get", f"/flats/{a['flat1'].id}/people", None),
        ("get", f"/register/{a['sid']}", None), ("get", f"/billed/{a['sid']}", None),
    ]
    wrong = []
    for who in ("admin", "manager", "treasurer", "owner"):
        for method, path, body in calls:
            kwargs = {} if body is None else {"json": body}
            res = client.request(method.upper(), f"{API}{path}", headers=b[who]["headers"], **kwargs)
            if res.status_code not in (403, 404):
                wrong.append((who, method, path, res.status_code))
        res = client.get(f"/api/v1/billing/receipts/{number}/pdf", headers=b[who]["headers"])
        # both societies number their own receipts, so b may have a receipt of the same number; never a's
        if res.status_code == 200:
            wrong.append((who, "billing receipt", res.status_code))
    for who in ("admin", "manager", "treasurer", "owner"):
        got = client.get(f"{API}/flats/{a['flat1'].id}/unpaid", headers=b[who]["headers"]).json()
        if got["count"]:
            wrong.append((who, "unpaid", got))
    assert wrong == []
    # ids of one society inside a request of another
    for body in ({"society_id": a["sid"], "flat_id": str(a["flat1"].id)},
                 {"society_id": b["sid"], "flat_id": str(a["flat1"].id)}):
        res = client.post(f"{API}/requests", headers=b["manager"]["headers"], json={
            **body, "shifting_type": "outward", "expected_date": str(TODAY), "tenant_name": "T",
            "contact_number": "9876543210"})
        assert res.status_code in (403, 404), res.text
    theirs = Tenant(flat_id=a["flat1"].id, full_name="Their Tenant", phone="9000000003", is_active=True)
    db.add(theirs)
    db.commit()
    ask(client, b, tenant_id=str(theirs.id), expect=422)
    mine = approved(client, b)
    for action, body in (("link", {"line_item_id": str(line.id)}),
                         ("dismiss", {"line_item_id": str(line.id), "reason": "abc"})):
        res = client.post(f"{API}/requests/{mine['id']}/billed/{action}", headers=b["admin"]["headers"], json=body)
        assert res.status_code in (403, 404, 409, 422), res.text
    for params in ({"flat_id": str(a["flat1"].id)}, {}):
        rows = _register(client, b, **params).json()["rows"]
        assert "a7@" not in str(rows) and done["request_number"] + " Shifting Society a7" not in str(rows)
        assert all(x.get("society") in (None, "", "Shifting Society a7x") for x in rows)
    assert db.get(ShiftingRequest, uuid.UUID(wid)).status == "submitted"


def test_a_receipt_waiting_for_the_treasurer_is_not_yet_in_the_bank_reconciliation(client, db):
    r = _set_up(client, db, "a8")
    bank = _bank(client, r)
    _entry_person(db, r, "a8")
    done = pay(client, r, approved(client, r), who="entry", payment_mode="upi", transaction_ref="UTR5566",
               cash_bank_account_id=bank)
    (voucher,) = db.query(Voucher).filter_by(source_id=uuid.UUID(done["payments"][0]["id"])).all()
    assert _brs(client, r, bank)["deposits_not_cleared"] == []
    res = client.post(f"{ACCOUNTS}/vouchers/{voucher.id}/approve", headers=r["treasurer"]["headers"], json={})
    assert res.status_code == 200, res.text
    assert [Decimal(x["amount"]) for x in _brs(client, r, bank)["deposits_not_cleared"]] == [5000]


def test_a_receipt_cancelled_after_its_year_closed_frees_the_statement_row_too(client, db):
    r = _set_up(client, db, "a9")
    bank = _bank(client, r)
    start = TODAY.year if TODAY.month >= 4 else TODAY.year - 1
    then, fy = date(start, 3, 15), f"{start - 1}-{str(start)[2:]}"
    p = pay(client, r, approved(client, r), payment_date=str(then), payment_mode="upi", transaction_ref="UTR9911",
            cash_bank_account_id=bank)["payments"][0]
    _import(client, r, bank, f"Date,Description,Amount\n{then},UPI CR UTR9911,5000.00\n")
    assert _auto(client, r, bank)["matched"] == 1
    closed = client.post(f"{ACCOUNTS}/years/{r['sid']}/{fy}/close", headers=r["admin"]["headers"], json={})
    assert closed.status_code in (200, 201), closed.text
    res = client.post(f"{API}/payments/{p['id']}/cancel", headers=r["admin"]["headers"], json={"reason": "Returned"})
    assert res.status_code == 200, res.text
    assert res.json()["payments"][0]["posting_status"] == "reversed"
    rows = client.get(f"{ACCOUNTS}/bank-reconciliation/{r['sid']}/rows", headers=r["admin"]["headers"],
                      params={"account_id": bank}).json()
    assert [(x["match_status"], x["matched_entry_id"]) for x in rows] == [("unmatched", None)]
