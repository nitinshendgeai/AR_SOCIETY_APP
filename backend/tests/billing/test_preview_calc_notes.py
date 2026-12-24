"""Each preview line says how its amount was worked out, from the charge head's own settings."""
from datetime import date, timedelta

from app.models.vehicle import VehicleType
from app.modules.parking.models.parking import ParkingZone
from tests.billing.test_budget_suggestions import _bill, _charge_from_element, _rig as _expense_rig
from tests.billing.test_maintenance_calculation import _charge, _cycle, _preview, _rig, _settings
from tests.billing.test_parking_zone_heads import _zone
from tests.billing.test_period_expense_billing import _cycle_dates
from tests.billing.test_two_wheeler_parking import _slot

B = "/api/v1/billing"


def _calc(preview, flat_label="A / 101"):
    flat = next(f for f in preview["flats"] if f["flat_label"] == flat_label)
    return {l["description"]: l["calc"] for l in flat["lines"]}


def test_each_basis_explains_its_own_amount(client, db):
    society, flats, h = _rig(db, "cn1", areas=(600, 1200))
    _settings(client, h, society.id, construction_cost_per_sqft="2000")
    _charge(client, h, society.id, "Service Charges", "fixed", "1500", is_service_charge=True)
    _charge(client, h, society.id, "Property Tax", "per_sqft", "2")
    _charge(client, h, society.id, "Lift", "budget_equal", "12000")
    _charge(client, h, society.id, "Water", "budget_area", "36000")
    _charge(client, h, society.id, "Repair Fund", "service_charge_pct", "0.75")
    _charge(client, h, society.id, "Sinking Fund", "construction_cost_pct", "0.25")
    p = _preview(client, h, _cycle(client, h, society.id, frequency="quarterly"))
    c = _calc(p)                                                                  # flat 101, 600 sq ft, 3 months
    assert c["Service Charges"] == "₹1,500 per flat per month × 3 mo"
    assert c["Property Tax"] == "₹2 per sq ft per month × 600 sq ft × 3 mo"
    assert c["Lift"] == "Yearly budget ₹12,000 ÷ 2 flats ÷ 12 × 3 mo"
    assert c["Water"] == "Yearly budget ₹36,000 × (600 of 1,800 sq ft) ÷ 12 × 3 mo"
    assert c["Repair Fund"] == "0.75% of this flat's service charges ₹4,500"
    assert c["Sinking Fund"] == "0.25% a year of construction cost (600 sq ft × ₹2,000) ÷ 12 × 3 mo"


def test_zone_heads_and_parking_say_how_many_slots(client, db):
    society, flats, h = _rig(db, "cn2")
    tower = _zone(db, society)
    _slot(db, society, tower, flats[0], "T1", VehicleType.CAR)
    _slot(db, society, tower, flats[0], "T2", VehicleType.CAR)
    _slot(db, society, tower, flats[1], "T3", VehicleType.CAR)
    db.commit()
    _charge(client, h, society.id, "Tower AMC", "fixed", "250", charge_type="parking", parking_zone_id=str(tower.id))
    _charge(client, h, society.id, "Tower Fire", "budget_equal", "3600", charge_type="parking", parking_zone_id=str(tower.id))
    _charge(client, h, society.id, "Parking", "parking", "800", charge_type="parking")
    c = _calc(_preview(client, h, _cycle(client, h, society.id)))
    assert c["Tower AMC"] == "₹250 per slot per month × 2 slots × 1 mo"
    assert c["Tower Fire"] == "Yearly budget ₹3,600 ÷ 3 slots in the zone ÷ 12 × 2 slots × 1 mo"
    assert c["Parking"].startswith("2 slots at ₹800 per month")


def test_a_period_expense_head_shows_the_pool_and_the_shares(client, db):
    society, admin, manager, _ = _expense_rig(db, "cn3")
    head = _charge_from_element(client, manager, society.id, "housekeeping", basis="per_sqft", default_amount="1",
                                auto_from_expenses=True, expense_mode="period")
    today = date.today()
    cycle_id = _cycle_dates(client, manager, society.id, today - timedelta(days=10), today + timedelta(days=20), "CN3")
    _bill(client, admin, society.id, "housekeeping", "10000.00", today)
    pv = client.get(f"{B}/cycles/{cycle_id}/preview", headers=manager).json()
    note = next(l["calc"] for f in pv["flats"] for l in f["lines"] if l["description"] == head["name"])
    assert note.startswith("Actual expenses ₹10,000") and "shared by area" in note and "sq ft ×" in note


def test_the_tower_preview_lines_carry_the_note_too(client, db):
    society, flats, h = _rig(db, "cn4")
    tower = _zone(db, society)
    _slot(db, society, tower, flats[0], "T1", VehicleType.CAR)
    db.commit()
    _charge(client, h, society.id, "Tower AMC", "fixed", "250", charge_type="parking", parking_zone_id=str(tower.id))
    p = client.get(f"{B}/cycles/{_cycle(client, h, society.id)}/tower-parking-preview", headers=h).json()
    assert p["flats"][0]["lines"][0]["calc"] == "₹250 per slot per month × 1 slot × 1 mo"


def test_the_preview_says_which_heads_bill_actual_expenses(client, db):
    society, admin, manager, _ = _expense_rig(db, "src1")
    _charge_from_element(client, manager, society.id, "housekeeping", basis="per_sqft", default_amount="1",
                         auto_from_expenses=True, expense_mode="period")
    _charge_from_element(client, manager, society.id, "security", basis="per_sqft", default_amount="2")
    _charge_from_element(client, manager, society.id, "lift_maintenance", basis="per_sqft", default_amount="1",
                         auto_from_expenses=True, expense_mode="period")          # no lift spend this cycle
    _charge_from_element(client, manager, society.id, "pest_control", basis="budget_equal", default_amount="1200",
                         auto_from_expenses=True, expense_mode="trailing")        # no spend in the window: typed fallback
    today = date.today()
    cycle_id = _cycle_dates(client, manager, society.id, today - timedelta(days=10), today + timedelta(days=20), "SRC1")
    _bill(client, admin, society.id, "housekeeping", "10000.00", today)
    pv = client.get(f"{B}/cycles/{cycle_id}/preview", headers=manager).json()
    heads = {h["name"]: h for h in pv["heads"]}
    assert heads["Housekeeping"]["source"] == "actual" and heads["Housekeeping"]["billed"] is True
    assert heads["Lift Maintenance"]["source"] == "actual" and heads["Lift Maintenance"]["billed"] is False
    assert heads["Security Services"]["source"] == "typed"
    assert [h["name"] for h in pv["heads"]][:2] == ["Housekeeping", "Lift Maintenance"]      # actual-expense heads first
    sources = {l["description"]: l["source"] for f in pv["flats"] for l in f["lines"]}
    assert sources["Housekeeping"] == "actual" and sources["Security Services"] == "typed"
    assert "Lift Maintenance" not in sources                                                 # nothing spent: no line
