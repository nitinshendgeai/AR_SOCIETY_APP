"""
One-off: load a society's maintenance charge heads from its approved maintenance sheet ("Maintenance & Fund
Calculation": AR IANA Residency, 333 flats). DRY RUN unless --apply.

    python scripts/load_maintenance_sheet.py <SOCIETY_CODE>            # dry run: prints what would change, writes nothing
    python scripts/load_maintenance_sheet.py <SOCIETY_CODE> --apply

Run it from backend/ against the database in DATABASE_URL. It is not a migration; nothing runs it automatically.

The amounts are the sheet's own and nothing else - no element default is changed or invented:

* Running heads: the sheet's ANNUAL amount, split equally over the society's flats (basis "annual budget, split
  equally"), so each flat pays annual / flats / 12 a month - the sheet's "Monthly per Flat" column.
* Funds (Major Repair / Repair / Sinking): the sheet's fixed rupees per flat per month (200 / 150 / 50), not the
  bye-law percentage the elements default to.
* Every head is switched to "typed amount" (not "budget from expenses"), as the sheet is a budget.

What it does, per society: adds the standard elements, ledgers and links it lacks (the same as "Apply standard links");
re-links the Audit Fees, Legal Fees and Office & General Expenses ledgers to their own elements ONLY where they still
point at Service Charges (a link the society chose itself is left alone); creates or updates one charge head per
sheet row. Bills already generated are never recalculated. The Tower Parking block is NOT loaded here: enter it in
Parking billing (see the figures printed at the end).
"""
import argparse
import os
import sys
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.models.society import Society  # noqa: E402
from app.modules.accounts.models.accounts import Account  # noqa: E402
from app.modules.accounts.services.chart_of_accounts import link_default_elements, seed_society_defaults  # noqa: E402
from app.modules.billing.models.billing import (  # noqa: E402
    ChargeBasis, MaintenanceChargeConfig, MaintenanceElement,
)
from app.modules.billing.services.standard_elements import seed_standard_elements  # noqa: E402

D = Decimal
EQUAL, FIXED = ChargeBasis.BUDGET_EQUAL, ChargeBasis.FIXED

# element code, head name on the bill, basis, amount (annual for equal-budget heads, per flat per month for fixed)
SHEET = [
    ("security", "Security", EQUAL, D("3772620.48")),
    ("housekeeping", "Housekeeping", EQUAL, D("4560000.00")),
    ("common_electricity", "Adani Electricity", EQUAL, D("3000000.00")),
    ("lift_maintenance", "Lifts", EQUAL, D("1782708.00")),
    ("pest_control", "Pest Control", EQUAL, D("51996.00")),
    ("gym_maintenance", "Gym", EQUAL, D("18000.00")),
    ("cctv", "CCTV", EQUAL, D("45996.00")),
    ("cleaning_material", "Cleaning Material", EQUAL, D("120000.00")),
    ("main_gate_security", "Main Gate Security", EQUAL, D("222000.00")),
    ("fire_safety", "Fire", EQUAL, D("165000.00")),
    ("ac_maintenance", "AC", EQUAL, D("26004.00")),
    ("legal_charges", "Legal", EQUAL, D("49992.00")),
    ("water_charges", "BMC Water Bill", EQUAL, D("960000.00")),          # equal per flat, as the sheet does
    ("audit_charges", "Auditor", EQUAL, D("27996.00")),
    ("petty_cash", "Petty Cash", EQUAL, D("144000.00")),
    ("major_repair_fund", "Major Repair Fund", FIXED, D("200.00")),
    ("repair_fund", "Repair Fund", FIXED, D("150.00")),
    ("sinking_fund", "Sinking Fund", FIXED, D("50.00")),
]
SHEET_MONTHLY_TOTAL = D("1378726.04")           # the sheet's TOTAL row, for the check against the flat count

# Expense ledgers that move to their own element - only when they still point at Service Charges (or nowhere).
RELINK = {"audit_fees": "audit_charges", "legal_fees": "legal_charges", "office_expenses": "petty_cash"}

TOWER_PARKING = ("Tower Parking (enter in Parking billing): Lift AMC 1,180,000/yr (98,333/mo), Valet 300,000/yr "
                 "(25,000/mo), Electricity 84,000/yr (7,000/mo); 71 slots = 1,835.68 per slot per month. "
                 "Leave the fire AMC off and the car-parking rate empty.")


def monthly_per_flat(basis, amount, flats):
    return amount if basis == FIXED else (amount / flats / 12 if flats else D(0))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("society_code")
    ap.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    args = ap.parse_args()

    from app.db.session import get_session_factory
    from app.models.flat import Flat
    db = get_session_factory()()
    try:
        society = db.query(Society).filter(Society.society_code == args.society_code).first()
        if society is None:
            print(f"No society with code {args.society_code!r}")
            return 1
        flats = db.query(Flat).filter(Flat.wing.has(society_id=society.id), Flat.is_active == True).count()  # noqa: E712
        print(f"{society.name}: {flats} active flats")

        seed_society_defaults(db, society.id)
        seed_standard_elements(db, society.id)
        link_default_elements(db, society.id)
        db.flush()
        elements = {e.code: e for e in db.query(MaintenanceElement).filter(MaintenanceElement.society_id == society.id)}

        for key, code in RELINK.items():
            acct = db.query(Account).filter(Account.society_id == society.id, Account.system_key == key).first()
            el, sc = elements.get(code), elements.get("service_charges")
            if acct is not None and el is not None and acct.maintenance_element_id in (None, sc.id if sc else None):
                if acct.maintenance_element_id != el.id:
                    print(f"  link: ledger '{acct.name}' -> {el.name}")
                acct.maintenance_element_id = el.id

        total = D(0)
        for code, name, basis, amount in SHEET:
            el = elements[code]
            per_flat = monthly_per_flat(basis, amount, flats)
            total += per_flat * flats
            head = db.query(MaintenanceChargeConfig).filter(
                MaintenanceChargeConfig.society_id == society.id, MaintenanceChargeConfig.element_id == el.id,
                MaintenanceChargeConfig.is_active == True).first()                                  # noqa: E712
            verb = "update" if head else "create"
            before = f" (was {head.basis.value} {head.default_amount})" if head else ""
            print(f"  {verb:6} {name:20} {basis.value:13} {amount:>13,.2f}  = {per_flat:>9,.2f} per flat/month{before}")
            if head is None:
                head = MaintenanceChargeConfig(society_id=society.id, element_id=el.id, charge_type=el.category)
                db.add(head)
            head.name, head.basis, head.default_amount = name, basis, amount
            head.is_per_sqft, head.is_service_charge, head.gst_applicable = False, el.is_service_charge, el.gst_applicable
            head.auto_from_expenses, head.is_active = False, True
        print(f"Monthly total at {flats} flats: {total:,.2f} (sheet: {SHEET_MONTHLY_TOTAL:,.2f})")
        if flats != 333:
            print(f"  NOTE: the sheet was made for 333 flats; the equal-budget heads divide by {flats}.")
        print(TOWER_PARKING)

        if args.apply:
            db.commit()
            print("Applied.")
        else:
            db.rollback()
            print("Dry run: nothing written. Re-run with --apply.")
        return 0
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
