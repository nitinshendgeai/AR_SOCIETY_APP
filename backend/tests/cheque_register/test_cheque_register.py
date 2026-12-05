"""The cheque register over the API: cheque books and their leaves, cheques issued and received, deposits, bounces,
stale and post-dated cheques, the register and its PDF."""
from datetime import date, timedelta
from decimal import Decimal as D
from io import BytesIO

from tests.conftest import make_society, make_user

API = "/api/v1/cheques"
TODAY = date.today()


def _society(db, tag):
    society = make_society(db, f"Cheque Society {tag}")
    who = make_user(db, f"adm@chq{tag}.test", role="Society Admin")
    who["user"].society_id = society.id
    db.commit()
    return society, who["headers"]


def _book(client, h, first=100001, last=100010, **over):
    r = client.post(f"{API}/books", headers=h, json={"bank_name": "Cosmos Bank", "first_number": first, "last_number": last, **over})
    assert r.status_code == 201, r.text
    return r.json()


def _issue(client, h, book, number, amount="5000", days=0, **over):
    body = {"direction": "issued", "cheque_book_id": book["id"], "cheque_number": str(number), "party_name": "ABC Plumbers",
            "amount": amount, "cheque_date": str(TODAY - timedelta(days=days)), **over}
    return client.post(API, headers=h, json=body)


def _receive(client, h, number="555001", days=0, **over):
    body = {"direction": "received", "cheque_number": number, "bank_name": "HDFC Bank", "party_name": "Mrs Rao, A-101",
            "amount": "4000", "cheque_date": str(TODAY - timedelta(days=days)), **over}
    return client.post(API, headers=h, json=body)


def test_a_cheque_book_tracks_its_leaves_and_flags_skipped_numbers(client, db):
    society, h = _society(db, "b1")
    book = _book(client, h)
    assert book["leaves"] == 10 and book["remaining"] == 10 and book["next_number"] == 100001
    assert _issue(client, h, book, 100001).status_code == 201
    assert _issue(client, h, book, 100004).status_code == 201
    books = client.get(f"{API}/society/{society.id}/books", headers=h).json()
    assert books[0]["used"] == 2 and books[0]["remaining"] == 8 and books[0]["skipped"] == [100002, 100003]
    assert books[0]["next_number"] == 100005
    assert _issue(client, h, book, 100001).status_code == 409           # used already
    assert _issue(client, h, book, 100099).status_code == 422           # not a leaf of the book
    assert client.post(f"{API}/books", headers=h, json={"bank_name": "Cosmos Bank", "first_number": 100008, "last_number": 100020}).status_code == 409
    assert client.post(f"{API}/books", headers=h, json={"bank_name": "Cosmos Bank", "first_number": 5, "last_number": 2}).status_code == 422
    closed = client.post(f"{API}/books/{book['id']}/close", headers=h).json()
    assert closed["status"] == "closed" and closed["next_number"] is None
    assert _issue(client, h, book, 100006).status_code == 409           # book closed


def test_an_issued_cheque_goes_through_to_cleared_or_is_cancelled_or_stopped(client, db):
    society, h = _society(db, "i1")
    book = _book(client, h)
    a = _issue(client, h, book, 100001).json()
    assert a["status"] == "issued" and a["bank_name"] == "Cosmos Bank" and a["stale"] is False
    cleared = client.post(f"{API}/{a['id']}/action", headers=h, json={"action": "clear", "on": str(TODAY)}).json()
    assert cleared["status"] == "cleared" and cleared["cleared_on"] == str(TODAY)
    assert client.post(f"{API}/{a['id']}/action", headers=h, json={"action": "cancel", "note": "x"}).status_code == 409
    b = _issue(client, h, book, 100002).json()
    assert client.post(f"{API}/{b['id']}/action", headers=h, json={"action": "cancel"}).status_code == 422      # needs a reason
    assert client.post(f"{API}/{b['id']}/action", headers=h, json={"action": "cancel", "note": "Wrong payee"}).json()["status"] == "cancelled"
    c = _issue(client, h, book, 100003).json()
    assert client.post(f"{API}/{c['id']}/action", headers=h, json={"action": "stop", "note": "Lost"}).json()["status"] == "stopped"
    assert client.post(f"{API}/{c['id']}/action", headers=h, json={"action": "reopen"}).status_code == 409     # not reissued
    assert client.post(f"{API}/{c['id']}/action", headers=h, json={"action": "deposit"}).status_code == 409    # issued cheques are not deposited
    books = client.get(f"{API}/society/{society.id}/books", headers=h).json()
    assert books[0]["used"] == 3 and books[0]["cancelled"] == 2


def test_a_cheque_left_uncleared_for_three_months_is_stale(client, db):
    society, h = _society(db, "s1")
    book = _book(client, h)
    old = _issue(client, h, book, 100001, days=120).json()
    fresh = _issue(client, h, book, 100002, days=20).json()
    assert old["stale"] is True and fresh["stale"] is False
    reg = client.get(f"{API}/society/{society.id}", headers=h, params={"direction": "issued", "status": "stale"}).json()
    assert [r["cheque_number"] for r in reg["rows"]] == ["100001"] and reg["stale_count"] == 1
    assert reg["open_count"] == 2 and D(reg["open_amount"]) == D(10000)


def test_a_received_cheque_is_held_deposited_then_cleared_or_bounced(client, db):
    society, h = _society(db, "r1")
    post = _receive(client, h, "555001", days=-10).json()
    assert post["status"] == "held" and post["post_dated"] is True and post["ready_to_deposit"] is False
    assert client.post(f"{API}/{post['id']}/action", headers=h, json={"action": "deposit"}).status_code == 422  # before its date
    now = _receive(client, h, "555002").json()
    assert now["ready_to_deposit"] is True
    dep = client.post(f"{API}/{now['id']}/action", headers=h, json={"action": "deposit", "on": str(TODAY)}).json()
    assert dep["status"] == "deposited" and dep["deposited_on"] == str(TODAY)
    bounced = client.post(f"{API}/{dep['id']}/action", headers=h, json={"action": "bounce", "note": "Insufficient funds", "bounce_charge": "250"}).json()
    assert bounced["status"] == "bounced" and D(bounced["bounce_charge"]) == D(250) and bounced["status_note"] == "Insufficient funds"
    back = client.post(f"{API}/{dep['id']}/action", headers=h, json={"action": "reopen"}).json()
    assert back["status"] == "held" and back["bounce_charge"] is None
    again = client.post(f"{API}/{dep['id']}/action", headers=h, json={"action": "deposit", "on": str(TODAY)}).json()
    ok = client.post(f"{API}/{again['id']}/action", headers=h, json={"action": "clear", "on": str(TODAY)}).json()
    assert ok["status"] == "cleared" and ok["cleared_on"] == str(TODAY)
    assert client.post(f"{API}/{ok['id']}/action", headers=h, json={"action": "bounce", "note": "late"}).status_code == 409
    assert client.post(f"{API}/{ok['id']}/action", headers=h, json={"action": "stop", "note": "x"}).status_code == 409


def test_the_register_filters_and_totals_by_status(client, db):
    society, h = _society(db, "g1")
    a = _receive(client, h, "700001", amount="1000").json()
    _receive(client, h, "700002", amount="2000", days=-5)
    c = _receive(client, h, "700003", amount="3000", party_name="Mr Shah, B-202").json()
    client.post(f"{API}/{c['id']}/action", headers=h, json={"action": "deposit"})
    client.post(f"{API}/{c['id']}/action", headers=h, json={"action": "clear"})
    reg = client.get(f"{API}/society/{society.id}", headers=h, params={"direction": "received"}).json()
    by = {t["status"]: t for t in reg["totals"]}
    assert by["held"]["count"] == 2 and D(by["held"]["amount"]) == D(3000) and by["cleared"]["count"] == 1
    assert reg["open_count"] == 2 and reg["post_dated_count"] == 1 and reg["ready_count"] == 1
    assert len(reg["rows"]) == 3
    only = client.get(f"{API}/society/{society.id}", headers=h, params={"direction": "received", "status": "ready"}).json()
    assert [r["id"] for r in only["rows"]] == [a["id"]]
    found = client.get(f"{API}/society/{society.id}", headers=h, params={"direction": "received", "search": "shah"}).json()
    assert [r["cheque_number"] for r in found["rows"]] == ["700003"]
    assert client.get(f"{API}/society/{society.id}", headers=h, params={"direction": "issued"}).json()["rows"] == []


def test_the_inputs_are_checked_and_duplicates_refused(client, db):
    society, h = _society(db, "v1")
    for bad in ({"amount": "0"}, {"cheque_number": " "}, {"party_name": ""}, {"bank_name": None}, {"direction": "sent"}):
        assert _receive(client, h, **bad).status_code == 422, bad
    assert _receive(client, h, "800001").status_code == 201
    assert _receive(client, h, "800001").status_code == 409                       # same bank, number and drawer
    assert _receive(client, h, "800001", party_name="Someone else").status_code == 201   # numbers recur across drawers
    book = _book(client, h)
    assert _receive(client, h, "800002", cheque_book_id=book["id"]).status_code == 422
    assert client.post(API, headers=h, json={"direction": "issued", "cheque_number": "1", "party_name": "X", "amount": "5",
                                             "cheque_date": str(TODAY)}).status_code == 422     # no book and no bank


def test_a_cheque_can_be_edited_while_open_only(client, db):
    society, h = _society(db, "e1")
    c = _receive(client, h, "900001").json()
    body = {"direction": "received", "cheque_number": "900001", "bank_name": "HDFC Bank", "party_name": "Mrs Rao, A-101",
            "amount": "4500", "cheque_date": str(TODAY)}
    assert D(client.put(f"{API}/{c['id']}", headers=h, json=body).json()["amount"]) == D(4500)
    assert client.put(f"{API}/{c['id']}", headers=h, json={**body, "direction": "issued", "bank_name": "X"}).status_code == 422
    client.post(f"{API}/{c['id']}/action", headers=h, json={"action": "deposit"})
    assert client.put(f"{API}/{c['id']}", headers=h, json=body).status_code == 409


def test_tenancy_and_roles(client, db):
    society, h = _society(db, "t1")
    other, h2 = _society(db, "t2")
    c = _receive(client, h, "950001").json()
    assert client.get(f"{API}/{c['id']}", headers=h2).status_code in (403, 404)
    assert client.get(f"{API}/society/{society.id}", headers=h2).status_code in (403, 404)
    mgr = make_user(db, "mgr@chqt1.test", role="Manager")
    mgr["user"].society_id = society.id
    db.commit()
    assert client.get(f"{API}/society/{society.id}", headers=mgr["headers"]).status_code == 403


def test_the_register_pdf(client, db):
    society, h = _society(db, "p1")
    _receive(client, h, "960001")
    r = client.get(f"{API}/society/{society.id}/pdf", headers=h, params={"direction": "received"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    from pdfminer.high_level import extract_text
    text = extract_text(BytesIO(r.content))
    assert "CHEQUES RECEIVED" in text and "960001" in text and "Mrs Rao" in text
