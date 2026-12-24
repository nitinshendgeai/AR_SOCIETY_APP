"""Change a charge head's amount from a billing cycle's start (Option 2): the head in force ends the day before and a new
head starts that day, so the cycle that starts the change bills only the new rate. The preview warns when a cycle has
two heads for the same thing in force."""
from datetime import date
from decimal import Decimal

from app.modules.billing.models.billing import MaintenanceChargeConfig
from tests.billing.test_maintenance_calculation import _charge, _preview, _rig

B = "/api/v1/billing"


def _cycle(client, h, society_id, name, start, end, due):
    r = client.post(f"{B}/cycles", headers=h, json={
        "society_id": str(society_id), "name": name, "cycle_start": start, "cycle_end": end, "due_date": due})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _amount_in(client, h, cycle_id, description):
    pv = _preview(client, h, cycle_id)
    amounts = {l["description"]: l["amount"] for f in pv["flats"] for l in f["lines"]}
    return amounts.get(description), pv


def _change(client, h, head_id, from_date, amount):
    return client.post(f"{B}/charges/{head_id}/change-rate", headers=h,
                       json={"from_date": from_date, "default_amount": amount})


def test_the_new_rate_applies_from_the_cycle_start_and_the_old_one_stops_the_day_before(client, db):
    society, flats, h = _rig(db, "crf1")
    head = _charge(client, h, society.id, "Security", "fixed", "1000")
    jan = _cycle(client, h, society.id, "January 2027", "2027-01-01", "2027-01-31", "2027-01-10")
    feb = _cycle(client, h, society.id, "February 2027", "2027-02-01", "2027-02-28", "2027-02-10")
    r = _change(client, h, head["id"], "2027-02-01", "1100")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ended"]["effective_to"] == "2027-01-31" and body["ended"]["is_active"] is True
    assert body["started"]["effective_from"] == "2027-02-01" and body["started"]["default_amount"] == "1100.00"
    assert body["started"]["name"] == "Security"
    assert _amount_in(client, h, jan, "Security")[0] == "1000.00"
    assert _amount_in(client, h, feb, "Security")[0] == "1100.00"


def test_a_date_that_is_not_a_cycle_start_is_refused(client, db):
    society, flats, h = _rig(db, "crf2")
    head = _charge(client, h, society.id, "Security", "fixed", "1000")
    _cycle(client, h, society.id, "February 2027", "2027-02-01", "2027-02-28", "2027-02-10")
    r = _change(client, h, head["id"], "2027-02-15", "1100")
    assert r.status_code == 422 and "not the start of a billing cycle" in r.json()["detail"]
    assert client.get(f"{B}/charges/{society.id}", headers=h).json()[0]["effective_to"] is None   # nothing changed


def test_a_change_from_before_the_head_starts_is_refused(client, db):
    society, flats, h = _rig(db, "crf3")
    head = _charge(client, h, society.id, "Security", "fixed", "1000")
    _cycle(client, h, society.id, "February 2027", "2027-02-01", "2027-02-28", "2027-02-10")
    assert client.patch(f"{B}/charges/{head['id']}", headers=h,
                        json={"effective_from": "2027-02-01"}).status_code == 200
    r = _change(client, h, head["id"], "2027-02-01", "1100")
    assert r.status_code == 422 and "Edit the head instead" in r.json()["detail"]


def test_a_second_head_for_the_same_thing_is_allowed_and_the_preview_warns_about_it(client, db):
    """Creating a second head is not blocked (one element may have a fixed head and a separate expense head, as before);
    the cycle preview says when both would be billed in the same cycle, so it is fixed before the bills are issued."""
    society, flats, h = _rig(db, "crf4")
    _charge(client, h, society.id, "Security", "fixed", "1000")                 # open-ended
    r = client.post(f"{B}/charges", headers=h, json={
        "society_id": str(society.id), "charge_type": "maintenance", "name": "Security", "basis": "fixed",
        "default_amount": "1100", "effective_from": "2027-02-01"})
    assert r.status_code == 201, r.text
    feb = _cycle(client, h, society.id, "February 2027", "2027-02-01", "2027-02-28", "2027-02-10")
    assert any("billed twice in this cycle" in w for w in _preview(client, h, feb)["warnings"])


def test_a_cycle_that_still_has_two_heads_for_the_same_thing_is_warned_about(client, db):
    """Heads made before the overlap rule, or edited in the database, can still overlap: the preview says so."""
    society, flats, h = _rig(db, "crf5")
    _charge(client, h, society.id, "Security", "fixed", "1000")
    db.add(MaintenanceChargeConfig(society_id=society.id, charge_type="maintenance", name="Security",
                                   basis="fixed", default_amount=Decimal("1100"),
                                   effective_from=date(2027, 1, 20), is_active=True))
    db.commit()
    feb = _cycle(client, h, society.id, "February 2027", "2027-02-01", "2027-02-28", "2027-02-10")
    pv = _preview(client, h, feb)
    assert any("billed twice in this cycle" in w and "Security" in w for w in pv["warnings"])
