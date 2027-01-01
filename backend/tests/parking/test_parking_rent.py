"""Rented parking register: a record of which flat let its parking to which, with no billing or accounts effect."""
from io import BytesIO

from openpyxl import load_workbook

from app.models.resident import Resident
from app.modules.accounts.models.accounts import Voucher
from app.modules.billing.models.billing import MaintenanceBill
from tests.conftest import make_flat, make_society, make_user, make_wing, place_in

URL = "/api/v1/parking/rents"


def _rig(db, tag):
    society = make_society(db, f"Rent {tag}")
    wing = make_wing(db, society.id, "A")
    owner, renter, third = (make_flat(db, wing.id, n) for n in ("101", "102", "103"))
    users = {}
    for key, role in (("admin", "Society Admin"), ("resident", "Resident")):
        u = make_user(db, f"{key}.{tag}@rent.test", role=role)
        place_in(db, u, society)
        users[key] = u
    db.add(Resident(full_name="=Owner Person", flat_id=owner.id, is_primary=True))
    db.add(Resident(full_name="Renter Person", flat_id=renter.id, is_primary=True))
    db.commit()
    return society, owner, renter, third, users


def _body(owner, renter, **extra):
    return {"owner_flat_id": str(owner.id), "renter_flat_id": str(renter.id), "monthly_rent": "1500",
            "start_date": "2026-01-01", "end_date": "2099-12-31", "parking_number": "P-7", **extra}


def test_record_list_change_and_remove(client, db):
    society, owner, renter, third, users = _rig(db, "a")
    h = users["admin"]["headers"]
    bills, vouchers = db.query(MaintenanceBill).count(), db.query(Voucher).count()

    r = client.post(URL, json=_body(owner, renter), headers=h)
    assert r.status_code == 201, r.text
    row = r.json()
    assert (row["owner_wing"], row["owner_flat"], row["renter_flat"], row["status"]) == ("A", "101", "102", "active")
    assert row["renter_name"] == "Renter Person" and row["monthly_rent"] == 1500

    r = client.put(f"{URL}/{row['id']}", json=_body(owner, renter, end_date="2026-01-31"), headers=h)
    assert r.status_code == 200 and r.json()["status"] == "ended", r.text
    register = f"{URL}/society/{society.id}"
    assert [x["id"] for x in client.get(register + "?status=ended", headers=h).json()] == [row["id"]]
    assert client.get(register + "?status=active", headers=h).json() == []

    assert client.delete(f"{URL}/{row['id']}", headers=h).status_code == 204
    assert client.get(register, headers=h).json() == []
    assert (db.query(MaintenanceBill).count(), db.query(Voucher).count()) == (bills, vouchers)


def test_rules(client, db):
    society, owner, renter, third, users = _rig(db, "b")
    h = users["admin"]["headers"]
    assert client.post(URL, json=_body(owner, owner), headers=h).status_code == 422
    assert client.post(URL, json=_body(owner, renter, end_date="2025-12-31"), headers=h).status_code == 422
    assert client.post(URL, json=_body(owner, renter, monthly_rent="-1"), headers=h).status_code == 422
    assert client.post(URL, json=_body(owner, renter), headers=h).status_code == 201
    # the same space cannot be let to someone else for the same days; another space can
    assert client.post(URL, json=_body(owner, third), headers=h).status_code == 409
    assert client.post(URL, json=_body(owner, third, parking_number="P-8"), headers=h).status_code == 201


def test_only_the_office_and_only_its_own_society(client, db):
    society, owner, renter, third, users = _rig(db, "c")
    other_society, o2, r2, _, other = _rig(db, "d")
    h, outsider = users["admin"]["headers"], other["admin"]["headers"]
    row = client.post(URL, json=_body(owner, renter), headers=h).json()
    resident = users["resident"]["headers"]
    register = f"{URL}/society/{society.id}"

    assert client.get(register, headers=resident).status_code == 403
    assert client.post(URL, json=_body(owner, renter), headers=resident).status_code == 403
    assert client.get(register, headers=outsider).status_code in (403, 404)
    assert client.get(register + "/file", headers=outsider).status_code in (403, 404)
    assert client.put(f"{URL}/{row['id']}", json=_body(o2, r2), headers=outsider).status_code == 404
    assert client.delete(f"{URL}/{row['id']}", headers=outsider).status_code == 404
    # another society's flat cannot be named in an entry
    assert client.post(URL, json=_body(owner, r2, parking_number="X"), headers=h).status_code == 404


def test_download_as_excel_and_pdf(client, db):
    society, owner, renter, third, users = _rig(db, "e")
    h = users["admin"]["headers"]
    client.post(URL, json=_body(owner, renter), headers=h)
    x = client.get(f"{URL}/society/{society.id}/file?format=xlsx", headers=h)
    assert x.status_code == 200
    ws = load_workbook(BytesIO(x.content)).active
    cells = [c.value for c in ws[4]]
    assert cells[1:9] == ["A", "101", "=Owner Person", "A", "102", "Renter Person", "P-7", 1500]
    assert ws.cell(4, 4).data_type == "s"          # a name is never a formula
    p = client.get(f"{URL}/society/{society.id}/file", headers=h)
    assert p.status_code == 200 and p.content[:4] == b"%PDF"
