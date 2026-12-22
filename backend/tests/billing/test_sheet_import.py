"""Loading a society's approved maintenance sheet onto its charge heads from a CSV / Excel file."""
import io

from app.modules.billing.models.billing import ChargeBasis, MaintenanceChargeConfig, MaintenanceElement
from tests.billing.test_budget_suggestions import _rig

CSV = """AR IANA RESIDENCY - MAINTENANCE & FUND CALCULATION
Monthly and annual expense estimate with per-flat contribution calculation
,,,,,
Sr. No.,Expense / Fund Head,Monthly Amount (₹),Annual Amount (₹),Monthly per Flat (₹),Annual per Flat (₹)
1,Security,"₹3,000.00","₹36,000.00",1000,12000
2,Cleanning Material,300,3600,100,1200
3,Main Gate Security,600,"7,200",200,2400
4,Pest Cantrol,150,1800,50,600
5,BMC Water Bill,900,10800,300,3600
6,Major Repair Fund,600,7200,200,2400
7,Sinking Fund,150,1800,50,600
8,Mystery Levy,30,360,10,120
TOTAL,,5730,68760,1910,22920
,,,,,
Tower Parking Maintenance,,,,,
Sr. No.,Expense / Fund Head,Annual Amount (₹),Monthly Amount (₹)
1,Lift AMC,"1,180,000","98,333"
"""


def _url(society):
    return f"/api/v1/billing/elements/{society.id}/sheet-import"


def _post(client, h, society, content=CSV, name="sheet.csv", apply=False):
    return client.post(_url(society), params={"apply": str(apply).lower()}, headers=h,
                       files={"sheet": (name, content if isinstance(content, bytes) else content.encode("utf-8"))})


def _heads(db, society):
    db.expire_all()
    return {e.code: h for h, e in db.query(MaintenanceChargeConfig, MaintenanceElement).join(
        MaintenanceElement, MaintenanceElement.id == MaintenanceChargeConfig.element_id).filter(
        MaintenanceChargeConfig.society_id == society.id)}


def test_preview_reads_the_table_matches_names_and_writes_nothing(client, db):
    society, _admin, manager, _res = _rig(db, "si1")
    r = _post(client, manager, society)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["applied"] is False and body["flats"] == 3
    rows = {x["label"]: x for x in body["rows"]}
    assert len(body["rows"]) == 8                                   # the tower parking block below TOTAL is not read
    assert rows["Cleanning Material"]["element_code"] == "cleaning_material"      # a typo is read as the element
    assert rows["Pest Cantrol"]["element_code"] == "pest_control"
    assert rows["Main Gate Security"]["element_code"] == "main_gate_security"
    assert rows["Security"]["basis"] == "budget_equal" and rows["Security"]["amount"] == "36000.00"
    assert rows["Security"]["per_flat_month"] == "1000.00"
    assert rows["BMC Water Bill"]["basis"] == "budget_equal"                      # equal, not the element's by-area default
    assert rows["Major Repair Fund"]["basis"] == "fixed" and rows["Major Repair Fund"]["amount"] == "200.00"
    assert rows["Sinking Fund"]["amount"] == "50.00"
    assert rows["Mystery Levy"]["action"] == "skip" and "No maintenance element" in rows["Mystery Levy"]["note"]
    assert body["summary"] == {"create": 7, "update": 0, "unchanged": 0, "skip": 1}
    assert _heads(db, society) == {}                                # nothing was written


def test_apply_creates_the_heads_and_a_second_import_changes_nothing(client, db):
    society, _admin, manager, _res = _rig(db, "si2")
    r = _post(client, manager, society, apply=True)
    assert r.status_code == 200, r.text
    assert r.json()["changed"] == 7
    heads = _heads(db, society)
    assert set(heads) == {"security", "cleaning_material", "main_gate_security", "pest_control", "water_charges",
                          "major_repair_fund", "sinking_fund"}
    assert (heads["security"].basis, str(heads["security"].default_amount)) == (ChargeBasis.BUDGET_EQUAL, "36000.00")
    assert (heads["major_repair_fund"].basis, str(heads["major_repair_fund"].default_amount)) == (ChargeBasis.FIXED, "200.00")
    assert heads["security"].is_service_charge is True and heads["sinking_fund"].is_service_charge is False
    assert heads["security"].auto_from_expenses is False
    again = _post(client, manager, society, apply=True).json()
    assert again["changed"] == 0 and again["summary"]["unchanged"] == 7


def test_an_existing_head_is_updated_to_the_sheet(client, db):
    society, _admin, manager, _res = _rig(db, "si3")
    _post(client, manager, society, apply=True)
    changed = CSV.replace('"₹36,000.00"', "48000").replace('"₹3,000.00"', "4000")
    r = _post(client, manager, society, content=changed, apply=True).json()
    assert r["changed"] == 1
    assert str(_heads(db, society)["security"].default_amount) == "48000.00"


def test_an_excel_file_is_read_like_the_csv(client, db):
    from openpyxl import Workbook
    society, _admin, manager, _res = _rig(db, "si4")
    wb = Workbook()
    ws = wb.active
    ws.append(["AR IANA RESIDENCY - MAINTENANCE & FUND CALCULATION"])
    ws.append(["Monthly and annual expense estimate with per-flat contribution calculation"])
    ws.append([])
    ws.append(["Sr. No.", "Expense / Fund Head", "Monthly Amount (₹)", "Annual Amount (₹)"])
    ws.append([1, "Security", 3000, 36000])
    ws.append([2, "Sinking Fund", 150, 1800])
    ws.append(["", "TOTAL", 3150, 37800])
    ws.append([])
    ws.append([1, "Lift AMC", 98333, 1180000])
    buf = io.BytesIO()
    wb.save(buf)
    r = _post(client, manager, society, content=buf.getvalue(), name="sheet.xlsx")
    assert r.status_code == 200, r.text
    assert [(x["element_code"], x["amount"]) for x in r.json()["rows"]] == [("security", "36000.00"), ("sinking_fund", "50.00")]


def test_a_file_without_the_table_is_refused(client, db):
    society, _admin, manager, _res = _rig(db, "si5")
    r = _post(client, manager, society, content="a,b\n1,2\n")
    assert r.status_code == 422 and "table" in r.json()["detail"].lower()


def test_only_a_manager_of_the_society_may_import(client, db):
    from tests.conftest import make_user, place_in
    society, _admin, _manager, _res = _rig(db, "si6")
    other, _a2, _m2, _r2 = _rig(db, "si7")
    mine = place_in(db, make_user(db, "mgr@si6own.com", role="Manager"), society)["headers"]
    theirs = place_in(db, make_user(db, "mgr@si7own.com", role="Manager"), other)["headers"]
    resident = place_in(db, make_user(db, "res@si6own.com", role="Resident"), society)["headers"]
    assert _post(client, resident, society).status_code == 403
    assert _post(client, theirs, society).status_code == 403          # another society's manager
    assert _post(client, mine, society).status_code == 200


def test_the_ledgers_follow_the_new_elements_only_where_they_were_on_service_charges(client, db):
    from app.modules.accounts.models.accounts import Account
    society, admin, _manager, _res = _rig(db, "si8")
    assert client.post(f"/api/v1/billing/elements/{society.id}/apply-standard-links", headers=admin).status_code == 200
    db.expire_all()
    ledgers = {a.system_key: a for a in db.query(Account).filter(Account.society_id == society.id)}
    service = db.query(MaintenanceElement).filter_by(society_id=society.id, code="service_charges").one()
    audit = db.query(MaintenanceElement).filter_by(society_id=society.id, code="audit_charges").one()
    ledgers["audit_fees"].maintenance_element_id = service.id          # an older society: audit fees were on Service Charges
    db.commit()
    r = _post(client, admin, society, apply=True).json()
    assert {"ledger": ledgers["audit_fees"].name, "element": audit.name} in r["ledger_links"]
    db.expire_all()
    assert db.get(Account, ledgers["audit_fees"].id).maintenance_element_id == audit.id


def test_a_society_that_already_uses_the_new_ledger_codes_can_still_import(client, db):
    """AR IANA had ledgers of its own on codes 4113-4116, which the new standard ledgers also use; the unique code
    index made the import fail with 'Duplicate entry'. The standard ledgers now take the next free code."""
    from app.modules.accounts.models.accounts import Account
    from app.modules.accounts.services.chart_of_accounts import seed_chart_of_accounts
    society, admin, _manager, _res = _rig(db, "si9")
    # a society whose books were made before the new ledgers existed, with its own ledgers on those codes
    seed_chart_of_accounts(db, society.id)
    db.commit()
    standard = db.query(Account).filter_by(society_id=society.id, system_key="cleaning_material").one()
    group_id = standard.group_id
    for key in ("cleaning_material", "ac_maintenance", "gym_maintenance", "main_gate_security"):
        db.delete(db.query(Account).filter_by(society_id=society.id, system_key=key).one())
    db.flush()
    for i, code in enumerate(("4113", "4114", "4115", "4116")):
        db.add(Account(society_id=society.id, group_id=group_id, code=code, name=f"Own ledger {i}"))
    db.commit()
    assert _post(client, admin, society).status_code == 200          # the preview
    r = _post(client, admin, society, apply=True)
    assert r.status_code == 200, r.text
    db.expire_all()
    codes = [a.code for a in db.query(Account).filter_by(society_id=society.id) if a.code]
    assert len(codes) == len(set(codes))
    assert db.query(Account).filter_by(society_id=society.id, system_key="cleaning_material").one().code not in ("4113",)


def test_a_switched_off_element_is_matched_and_switched_on_by_the_import(client, db):
    society, admin, _manager, _res = _rig(db, "si10")
    assert client.get(f"/api/v1/billing/elements/{society.id}", headers=admin).status_code == 200      # seeds
    db.expire_all()
    housekeeping = db.query(MaintenanceElement).filter_by(society_id=society.id, code="housekeeping").one()
    housekeeping.is_active = False
    db.commit()
    sheet = CSV.replace("Security,", "Housekeeping,", 1)
    preview = _post(client, admin, society, content=sheet).json()
    row = next(x for x in preview["rows"] if x["label"] == "Housekeeping")
    assert row["element_code"] == "housekeeping" and "switched off" in row["note"]
    _post(client, admin, society, content=sheet, apply=True)
    db.expire_all()
    assert db.query(MaintenanceElement).filter_by(society_id=society.id, code="housekeeping").one().is_active is True
    assert "housekeeping" in _heads(db, society)
