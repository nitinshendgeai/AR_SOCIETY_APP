"""The advance report: advance received per flat and, per month, billed / adjusted / due."""
from decimal import Decimal

from tests.billing.test_advance_import import _post, _row
from tests.billing.test_maintenance_billing import _charge, _cycle, _rig

B = "/api/v1/billing"


def test_report_shows_advance_and_what_each_month_took_of_it(client, db):
    society, flat1, flat2, manager, *_ = _rig(db, "ar1")
    h = manager["headers"]
    assert _post(client, h, [_row(2, "101", "6000"), _row(3, "102", "1000")], society=society).status_code == 200
    _charge(client, h, society.id, amount="2500.00")
    cycle_id = _cycle(client, h, society.id).json()["id"]
    assert client.post(f"{B}/cycles/{cycle_id}/generate-bills", headers=h).status_code == 200
    assert client.post(f"{B}/cycles/{cycle_id}/issue-all", headers=h).status_code == 200

    out = client.get(f"{B}/advance-report/{society.id}", headers=h)
    assert out.status_code == 200, out.text
    out = out.json()
    assert len(out["months"]) == 1 and out["months"][0]["cycle_id"] == cycle_id
    by = {r["flat_label"].split()[-1]: r for r in out["rows"]}
    a, b = by["101"], by["102"]
    assert a["advance_amount"] == "6000.00" and len(a["advance_dates"]) == 1 and a["advance_left"] == "3500.00"
    assert a["months"][cycle_id] == {"billed": "2500.00", "adjusted": "2500.00", "due": "0.00", "issued": True}
    assert b["advance_amount"] == "1000.00" and b["advance_left"] == "0.00"
    assert b["months"][cycle_id]["adjusted"] == "1000.00" and b["months"][cycle_id]["due"] == "1500.00"
    t = out["totals"]
    assert t["advance_amount"] == "7000.00" and t["total_billed"] == "5000.00"
    assert t["total_adjusted"] == "3500.00" and t["total_due"] == "1500.00"
    assert t["months"][cycle_id]["adjusted"] == "3500.00"


def test_wing_filter_and_manager_only(client, db):
    society, flat1, *_x, manager, resident, _o = _rig(db, "ar2")
    h = manager["headers"]
    _post(client, h, [_row(2, "101", "500")], society=society)
    assert client.get(f"{B}/advance-report/{society.id}", params={"wing": "Nope"}, headers=h).json()["rows"] == []
    assert client.get(f"{B}/advance-report/{society.id}", headers=resident["headers"]).status_code == 403
