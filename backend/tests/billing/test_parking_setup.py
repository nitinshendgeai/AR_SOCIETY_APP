"""Parking billing configured in one form, and picked up by the monthly cycle."""
from decimal import Decimal

from app.models.vehicle import VehicleType
from app.modules.parking.models.parking import ParkingZone
from tests.billing.test_maintenance_calculation import _charge, _cycle, _preview, _rig
from tests.billing.test_two_wheeler_parking import _slot

B = "/api/v1/billing"
D = Decimal


def _item(code, mode, amount=None, enabled=True):
    return {"code": code, "enabled": enabled, "mode": mode, "amount": amount}


def _setup(db, tag):
    society, flats, h = _rig(db, tag, areas=(600, 1200, 900))
    tower = ParkingZone(society_id=society.id, name="Tower")
    db.add(tower)
    db.flush()
    _slot(db, society, tower, flats[0], "T1", VehicleType.CAR)
    _slot(db, society, tower, flats[0], "T2", VehicleType.CAR)
    _slot(db, society, tower, flats[1], "T3", VehicleType.CAR)
    db.commit()
    return society, flats, h, tower


def _save(client, h, society, tower, **kw):
    body = {"zone_id": str(tower.id), "car_rate": "1500", "bike_rate": "200", "items": [], **kw}
    return client.put(f"{B}/parking-setup/{society.id}", json=body, headers=h)


def test_one_form_sets_up_parking_and_the_cycle_bills_it_per_slot(client, db):
    society, flats, h, tower = _setup(db, "ps1")
    r = _save(client, h, society, tower, items=[
        _item("tower_parking_amc", "monthly", "6000"),          # a monthly total shared over the 3 tower slots
        _item("tower_parking_wallet", "per_slot", "100"),
        _item("tower_parking_electricity", "per_slot", "50", enabled=False),
    ])
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["zone_name"] == "Tower" and got["car_rate"] == "1500.00" and got["bike_rate"] == "200.00"
    items = {i["code"]: i for i in got["items"]}
    assert items["tower_parking_amc"]["enabled"] and items["tower_parking_amc"]["mode"] == "monthly"
    assert items["tower_parking_amc"]["amount"] == "6000.00"                 # shown as the monthly total again
    assert not items["tower_parking_electricity"]["enabled"]
    assert items["tower_parking_amc"]["head_name"] == "Tower Parking AMC"

    p = _preview(client, h, _cycle(client, h, society.id))
    lines = {f["flat_label"]: {l["description"]: D(l["amount"]) for l in f["lines"]} for f in p["flats"]}
    two, one = lines["A / 101"], lines["A / 201"]
    assert two["Tower Parking AMC"] == D("4000.00") and one["Tower Parking AMC"] == D("2000.00")   # 6000 / 3 slots
    assert two["Wallet Salary"] == D("200.00") and one["Wallet Salary"] == D("100.00")
    assert two["Parking Charges"] == D("3000.00") and one["Parking Charges"] == D("1500.00")        # zone car rate
    assert "Parking Meter Bill" not in two                                                          # switched off
    assert "A / 301" not in lines                                                                   # no tower slot, nothing to bill


def test_saving_again_updates_the_same_heads_and_can_switch_a_cost_off(client, db):
    society, flats, h, tower = _setup(db, "ps2")
    _save(client, h, society, tower, items=[_item("tower_parking_wallet", "per_slot", "100")])
    r = _save(client, h, society, tower, car_rate=None, bike_rate=None,
              items=[_item("tower_parking_wallet", "per_slot", "120", enabled=False)])
    assert r.status_code == 200, r.text
    from app.modules.billing.models.billing import MaintenanceChargeConfig as Head
    heads = db.query(Head).filter(Head.society_id == society.id, Head.name == "Wallet Salary").all()
    assert len(heads) == 1 and heads[0].is_active is False and heads[0].default_amount == D("120")
    again = _save(client, h, society, tower, items=[_item("tower_parking_wallet", "per_slot", "130")]).json()
    assert next(i for i in again["items"] if i["code"] == "tower_parking_wallet")["enabled"] is True
    db.expire_all()
    assert db.query(Head).filter(Head.society_id == society.id, Head.name == "Wallet Salary").count() == 1   # reused, not duplicated


def test_the_bike_rate_is_charged_once_per_flat(client, db):
    society, flats, h, tower = _setup(db, "ps3")
    from app.models.vehicle import Vehicle
    _slot(db, society, tower, flats[0], "B1", VehicleType.MOTORCYCLE)     # only an allotted bike slot is charged
    db.add(Vehicle(society_id=society.id, flat_id=flats[1].id, vehicle_number="MH12BK9999", vehicle_type=VehicleType.MOTORCYCLE))
    db.commit()
    _save(client, h, society, tower)
    p = _preview(client, h, _cycle(client, h, society.id))
    flat = next(f for f in p["flats"] if f["flat_label"] == "A / 101")
    assert {l["description"]: l["amount"] for l in flat["lines"]}["Parking Charges — two-wheelers"] == "200.00"
    unallotted = next(f for f in p["flats"] if f["flat_label"] == "A / 201")          # a bike on file, no bike slot
    assert "Parking Charges — two-wheelers" not in {l["description"] for l in unallotted["lines"]}


def test_the_form_is_validated(client, db):
    society, flats, h, tower = _setup(db, "ps4")
    other, _, _ = _rig(db, "ps4b")
    foreign = ParkingZone(society_id=other.id, name="X")
    db.add(foreign)
    db.commit()
    assert _save(client, h, society, foreign).status_code == 422                                   # another society's zone
    assert _save(client, h, society, tower, items=[_item("tower_parking_amc", "monthly")]).status_code == 422   # amount missing
    assert _save(client, h, society, tower, items=[_item("nonsense", "actual")]).status_code == 422
    assert _save(client, h, society, tower, items=[_item("tower_parking_amc", "actual"),
                                                   _item("tower_parking_amc", "actual")]).status_code == 422
    assert _save(client, h, society, tower, car_rate="-5").status_code == 422
    assert client.put(f"{B}/parking-setup/{society.id}", json={"zone_id": str(tower.id)}).status_code in (401, 403)


def test_an_actual_expense_cost_cannot_double_bill_an_element(client, db):
    society, flats, h, tower = _setup(db, "ps5")
    elements = client.get(f"{B}/elements/{society.id}", headers=h).json()
    meter = next(e for e in elements if e["code"] == "tower_parking_electricity")
    base = {"society_id": str(society.id), "element_id": meter["id"], "basis": "fixed", "default_amount": "1"}
    assert client.post(f"{B}/charges", json={**base, "name": "Meter (plain)"}, headers=h).status_code == 201
    other = client.post(f"{B}/charges", json={**base, "auto_from_expenses": True, "expense_mode": "period",
                                              "name": "Meter (actual)"}, headers=h)
    assert other.status_code == 201, other.text
    r = _save(client, h, society, tower, items=[_item("tower_parking_electricity", "actual")])
    assert r.status_code == 422 and "twice" in r.json()["detail"]


def test_a_cost_billed_from_actual_expenses_is_a_period_head_and_shows_its_ledger_link(client, db):
    society, flats, h, tower = _setup(db, "ps6")
    got = _save(client, h, society, tower, items=[_item("tower_parking_electricity", "actual")]).json()
    meter = next(i for i in got["items"] if i["code"] == "tower_parking_electricity")
    assert meter["mode"] == "actual" and meter["amount"] is None and meter["enabled"]
    head = next(c for c in client.get(f"{B}/charges/{society.id}", headers=h).json() if c["name"] == "Parking Meter Bill")
    assert head["auto_from_expenses"] and head["expense_mode"] == "period" and head["parking_zone_id"] == str(tower.id)
