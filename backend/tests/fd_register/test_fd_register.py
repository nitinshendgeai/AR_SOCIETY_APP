"""The fixed deposit register over the API: adding, interest and tax, closing and renewing, the maturity ladder and the
financial-year statement."""
from datetime import date, timedelta
from decimal import Decimal as D
from io import BytesIO

from tests.conftest import make_society, make_user

API = "/api/v1/fixed-deposits"
TODAY = date.today()


def _society(db, tag):
    society = make_society(db, f"FD Society {tag}")
    who = make_user(db, f"adm@fd{tag}.test", role="Society Admin")
    who["user"].society_id = society.id
    db.commit()
    return society, who["headers"]


def _body(**over):
    return {"bank_name": "Cosmos Bank", "branch": "Kothrud", "fd_number": "FD-1001", "purpose": "Sinking fund",
            "principal": "100000", "rate_pct": "7", "interest_payout": "cumulative", "compounding": "quarterly",
            "start_date": str(TODAY - timedelta(days=180)), "maturity_date": str(TODAY + timedelta(days=185)), **over}


def test_adding_a_deposit_works_out_the_maturity_value_and_accrual(client, db):
    society, h = _society(db, "a1")
    r = client.post(API, headers=h, json=_body())
    assert r.status_code == 201
    fd = r.json()
    assert fd["status"] == "active" and fd["maturity_from_bank"] is False
    assert D("100000") < D(fd["maturity_value"]) < D("108000") and D(fd["expected_interest"]) == D(fd["maturity_value"]) - 100000
    assert D("3000") < D(fd["accrued_interest"]) < D("4000") and fd["days_to_maturity"] == 185
    # the bank's own maturity figure wins, and accrual follows it
    own = client.post(API, headers=h, json=_body(fd_number="FD-1002", maturity_value="108000")).json()
    assert own["maturity_from_bank"] is True and D(own["maturity_value"]) == D(108000) and D(own["expected_interest"]) == D(8000)


def test_the_inputs_are_checked(client, db):
    society, h = _society(db, "a2")
    for bad in ({"bank_name": " "}, {"fd_number": ""}, {"principal": "0"}, {"rate_pct": "30"}, {"interest_payout": "weekly"},
                {"maturity_date": str(TODAY - timedelta(days=200))}, {"maturity_value": "50000"}):
        assert client.post(API, headers=h, json=_body(**bad)).status_code == 422, bad
    assert client.post(API, headers=h, json=_body()).status_code == 201
    assert client.post(API, headers=h, json=_body()).status_code == 409                    # same bank and number
    assert client.post(API, headers=h, json=_body(bank_name="Other Bank")).status_code == 201


def test_the_register_totals_the_deposits_held(client, db):
    society, h = _society(db, "r1")
    client.post(API, headers=h, json=_body())
    client.post(API, headers=h, json=_body(fd_number="FD-2", bank_name="SBI", purpose="Repair fund", principal="50000"))
    data = client.get(f"{API}/society/{society.id}", headers=h).json()
    assert data["totals"]["count"] == 2 and D(data["totals"]["principal"]) == D(150000)
    assert data["totals"]["by_bank"] == {"Cosmos Bank": "100000.00", "SBI": "50000.00"}
    assert set(data["totals"]["by_purpose"]) == {"Sinking fund", "Repair fund"}
    assert [r["bank_name"] for r in client.get(f"{API}/society/{society.id}", params={"bank": "SBI"}, headers=h).json()["rows"]] == ["SBI"]
    pdf = client.get(f"{API}/society/{society.id}/pdf", headers=h)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    from pdfminer.high_level import extract_text
    text = extract_text(BytesIO(pdf.content))
    assert "FIXED DEPOSIT REGISTER" in text and "FD-1001" in text and "1,50,000.00" in text


def test_interest_and_tax_are_recorded_and_can_be_taken_back(client, db):
    society, h = _society(db, "i1")
    fd = client.post(API, headers=h, json=_body(interest_payout="quarterly")).json()
    got = client.post(f"{API}/{fd['id']}/interest", headers=h, json={"received_on": str(TODAY - timedelta(days=30)), "amount": "1750", "tds": "175"}).json()
    assert D(got["interest_received"]) == D(1750) and D(got["tds_deducted"]) == D(175) and len(got["interest"]) == 1
    assert client.post(f"{API}/{fd['id']}/interest", headers=h, json={"received_on": str(TODAY), "amount": "100", "tds": "200"}).status_code == 422
    assert client.post(f"{API}/{fd['id']}/interest", headers=h, json={"received_on": str(TODAY + timedelta(days=3)), "amount": "100"}).status_code == 422
    assert client.post(f"{API}/{fd['id']}/interest", headers=h, json={"received_on": str(TODAY - timedelta(days=400)), "amount": "100"}).status_code == 422
    back = client.delete(f"{API}/{fd['id']}/interest/{got['interest'][0]['id']}", headers=h).json()
    assert back["interest"] == [] and D(back["interest_received"]) == 0
    assert client.delete(f"{API}/{fd['id']}/interest/{got['interest'][0]['id']}", headers=h).status_code == 404


def test_closing_at_maturity_and_early(client, db):
    society, h = _society(db, "c1")
    due = client.post(API, headers=h, json=_body(start_date=str(TODAY - timedelta(days=365)), maturity_date=str(TODAY - timedelta(days=1)))).json()
    done = client.post(f"{API}/{due['id']}/close", headers=h, json={"closed_on": str(TODAY), "amount_received": "107000", "interest": "7000", "tds": "700"})
    assert done.status_code == 200 and done.json()["status"] == "matured" and D(done.json()["interest_received"]) == 7000
    assert client.post(f"{API}/{due['id']}/close", headers=h, json={"closed_on": str(TODAY), "amount_received": "1"}).status_code == 409
    early = client.post(API, headers=h, json=_body(fd_number="FD-E")).json()
    no_reason = client.post(f"{API}/{early['id']}/close", headers=h, json={"closed_on": str(TODAY), "amount_received": "103000", "interest": "3000"})
    assert no_reason.status_code == 422
    ok = client.post(f"{API}/{early['id']}/close", headers=h, json={"closed_on": str(TODAY), "amount_received": "103000", "interest": "3000", "reason": "Needed for lift repairs"}).json()
    assert ok["status"] == "closed" and ok["closed_on"] == str(TODAY) and D(ok["accrued_interest"]) < D(4000)
    assert client.put(f"{API}/{early['id']}", headers=h, json=_body(fd_number="FD-E")).status_code == 409
    open_rows = client.get(f"{API}/society/{society.id}", headers=h).json()["rows"]
    assert open_rows == []
    assert len(client.get(f"{API}/society/{society.id}", params={"status": ""}, headers=h).json()["rows"]) == 2


def test_a_closing_amount_must_make_sense(client, db):
    society, h = _society(db, "c2")
    fd = client.post(API, headers=h, json=_body()).json()
    for bad in ({"interest": "500", "amount_received": "100"}, {"interest": "100", "tds": "500", "amount_received": "1000"},
                {"closed_on": str(TODAY + timedelta(days=1))}, {"closed_on": str(TODAY - timedelta(days=400))}):
        r = client.post(f"{API}/{fd['id']}/close", headers=h, json={"closed_on": str(TODAY), "amount_received": "1000", "reason": "x", **bad})
        assert r.status_code == 422, bad


def test_renewing_links_the_new_deposit_to_the_old(client, db):
    society, h = _society(db, "n1")
    old = client.post(API, headers=h, json=_body(start_date=str(TODAY - timedelta(days=365)), maturity_date=str(TODAY - timedelta(days=1)))).json()
    body = {"closed_on": str(TODAY), "amount_received": "107000", "interest": "7000", "tds": "700", "new_fd_number": "FD-NEW",
            "new_principal": "107000", "new_rate_pct": "7.25", "new_maturity_date": str(TODAY + timedelta(days=365))}
    assert client.post(f"{API}/{old['id']}/renew", headers=h, json={**body, "new_fd_number": ""}).status_code == 422
    new = client.post(f"{API}/{old['id']}/renew", headers=h, json=body)
    assert new.status_code == 200
    n = new.json()
    assert n["fd_number"] == "FD-NEW" and n["status"] == "active" and n["renewed_from_id"] == old["id"] and n["purpose"] == "Sinking fund"
    assert n["start_date"] == str(TODAY) and D(n["principal"]) == 107000
    was = client.get(f"{API}/{old['id']}", headers=h).json()
    assert was["status"] == "renewed" and was["renewed_to_id"] == n["id"]
    assert client.post(f"{API}/{old['id']}/renew", headers=h, json={**body, "new_fd_number": "FD-X"}).status_code == 409
    assert client.post(f"{API}/{n['id']}/renew", headers=h, json={**body, "new_fd_number": "FD-NEW"}).status_code == 409   # number taken


def test_cancel_is_for_mistakes_only(client, db):
    society, h = _society(db, "x1")
    a = client.post(API, headers=h, json=_body()).json()
    assert client.post(f"{API}/{a['id']}/cancel", headers=h, json={"reason": " "}).status_code == 422
    assert client.post(f"{API}/{a['id']}/cancel", headers=h, json={"reason": "Entered twice"}).json()["status"] == "cancelled"
    assert client.get(f"{API}/society/{society.id}", params={"status": ""}, headers=h).json()["rows"] == []
    assert client.post(API, headers=h, json=_body()).status_code == 201                    # the number is free again
    b = client.post(API, headers=h, json=_body(fd_number="FD-B")).json()
    client.post(f"{API}/{b['id']}/interest", headers=h, json={"received_on": str(TODAY - timedelta(days=5)), "amount": "100"})
    assert client.post(f"{API}/{b['id']}/cancel", headers=h, json={"reason": "oops"}).status_code == 409


def test_the_maturity_ladder_groups_by_how_soon(client, db):
    society, h = _society(db, "l1")
    for n, days in (("FD-A", -3), ("FD-B", 10), ("FD-C", 45), ("FD-D", 80), ("FD-E", 120), ("FD-F", 400)):
        client.post(API, headers=h, json=_body(fd_number=n, start_date=str(TODAY - timedelta(days=500)), maturity_date=str(TODAY + timedelta(days=days))))
    lad = client.get(f"{API}/society/{society.id}/maturities", headers=h).json()
    got = {b["key"]: [f["fd_number"] for f in b["fds"]] for b in lad["buckets"]}
    assert got == {"overdue": ["FD-A"], "d30": ["FD-B"], "d60": ["FD-C"], "d90": ["FD-D"], "d180": ["FD-E"], "later": ["FD-F"]}
    assert sum(b["count"] for b in lad["buckets"]) == 6


def test_the_financial_year_statement_shows_earned_received_and_tax(client, db):
    society, h = _society(db, "f1")
    fy_start = date(TODAY.year if TODAY.month >= 4 else TODAY.year - 1, 4, 1)
    fy = f"{fy_start.year}-{str(fy_start.year + 1)[-2:]}"
    fd = client.post(API, headers=h, json=_body(interest_payout="yearly", start_date=str(fy_start), maturity_date=str(fy_start + timedelta(days=365)))).json()
    client.post(f"{API}/{fd['id']}/interest", headers=h, json={"received_on": str(fy_start + timedelta(days=1)), "amount": "500", "tds": "50"})
    st = client.get(f"{API}/society/{society.id}/interest", params={"fy": fy}, headers=h).json()
    assert st["fy"] == fy and len(st["rows"]) == 1
    row = st["rows"][0]
    assert D("6900") < D(row["accrued"]) <= D("7000") and D(row["received"]) == 500 and D(row["tds"]) == 50
    assert D(row["not_yet_received"]) == D(row["accrued"]) - 500
    assert client.get(f"{API}/society/{society.id}/interest", params={"fy": "2026-28"}, headers=h).status_code == 422
    assert client.get(f"{API}/society/{society.id}/interest", params={"fy": "2015-16"}, headers=h).json()["rows"] == []


def test_other_societies_are_out_of_reach(client, db):
    s1, h1 = _society(db, "z1")
    s2, h2 = _society(db, "z2")
    fd = client.post(API, headers=h1, json=_body()).json()
    assert client.get(f"{API}/{fd['id']}", headers=h2).status_code in (403, 404)
    assert client.get(f"{API}/society/{s1.id}", headers=h2).status_code in (403, 404)
    assert client.post(f"{API}/{fd['id']}/close", headers=h2, json={"closed_on": str(TODAY), "amount_received": "1"}).status_code in (403, 404)
