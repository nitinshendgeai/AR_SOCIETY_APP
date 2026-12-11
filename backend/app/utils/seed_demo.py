"""
Demo society for client presentations.

    cd backend
    DATABASE_URL="..." SECRET_KEY="..." python -m app.utils.seed_demo
    python -m app.utils.seed_demo --reset-passwords     # put every demo login back to the password below

Creates (or tops up) one fully set-up society, "AR Society Demo" (code ARSDEMO), built through the same path a real
registration uses (roles with their permissions and screens, chart of accounts, maintenance elements, designations and
shifts) so every module opens exactly as it does for a paying society, then adds sample wings, flats, residents,
vehicles and staff so the screens are not empty.

Unlike a real society the demo logins have a FIXED, publicly shown password and do not ask to change it, so the demo
can be handed over as-is. The society is ACTIVE (never a trial that runs out) and is its own tenant: its logins see
only its data. Do not put real data in it. Safe to run again: it only adds what is missing.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import calendar
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.flat import Flat, FlatType, OccupancyStatus
from app.models.resident import Resident, ResidentType
from app.models.role import Role
from app.models.society import AccountStatus, Society
from app.models.user import User, UserRole, UserStatus
from app.models.vehicle import Vehicle, VehicleType
from app.models.wing import Wing
from app.modules.accounts.services.chart_of_accounts import seed_society_defaults
from app.modules.onboarding.services.onboarding_service import EXTENDED_DEFAULT_ROLES, OnboardingService
from app.modules.staff.models.staff import Staff, StaffDepartment, StaffShift, StaffStatus

DEMO_NAME = "AR Society Demo"
DEMO_CODE = "ARSDEMO"
DEMO_DOMAIN = "arsdemo.com"
DEMO_PASSWORD = "Demo@12345"          # shown to the client on purpose: this society holds no real data

# (login prefix, display name, role)
DEMO_LOGINS = [
    ("admin",     "Demo Admin",            "Society Admin"),
    ("chairman",  "Demo Chairman",         "Committee Chairman"),
    ("secretary", "Demo Secretary",        "Committee Secretary"),
    ("treasurer", "Demo Treasurer",        "Committee Treasurer"),
    ("manager",   "Demo Manager",          "Manager"),
    ("accounts",  "Demo Accounts Clerk",   "Accounts Entry"),
    ("security",  "Demo Security Guard",   "Security Staff"),
    ("resident",  "Rahul Sharma",          "Resident"),
]

RESIDENTS = [   # (name, mobile, flat number)
    ("Rahul Sharma",  "9001001001", "A101"),
    ("Priya Patel",   "9001001002", "A102"),
    ("Amit Kumar",    "9001001003", "A201"),
    ("Sunita Joshi",  "9001001004", "B101"),
    ("Deepak Verma",  "9001001005", "B102"),
    ("Neha Deshmukh", "9001001006", "B201"),
    ("Vikram Rao",    "9001001007", "C101"),
    ("Anita Iyer",    "9001001008", "C102"),
]

STAFF = [       # (code, name, mobile, department)
    ("DEMO-001", "Ramesh Gaikwad", "9002002001", StaffDepartment.SECURITY),
    ("DEMO-002", "Suresh Pawar",   "9002002002", StaffDepartment.SECURITY),
    ("DEMO-003", "Lata Shinde",    "9002002003", StaffDepartment.HOUSEKEEPING),
    ("DEMO-004", "Anil Jadhav",    "9002002004", StaffDepartment.TECHNICAL),
]


def demo_email(prefix: str) -> str:
    return f"{prefix}@{DEMO_DOMAIN}"


def _get_society(db: Session) -> Society:
    society = db.query(Society).filter(Society.society_code == DEMO_CODE).first()
    today = date.today()
    fields = dict(
        name=DEMO_NAME, society_code=DEMO_CODE,
        address="Plot 12, Sector 7, MIDC", city="Mumbai", state="Maharashtra", pincode="400001", country="India",
        timezone="Asia/Kolkata", registration_number="MH/DEMO/2024", contact_person_name="Demo Admin",
        contact_email=demo_email("admin"), contact_phone="9000000000",
        emergency_contact_name="Demo Admin", emergency_contact_phone="9000000000",
        total_wings=3, total_flats=24, allowed_users=200, allowed_flats=500, allowed_storage_mb=5120,
        maintenance_day=5, late_fee_percent=2,
        # A paid-up society, not a trial: the demo must never lapse in the middle of a client meeting.
        account_status=AccountStatus.ACTIVE, is_trial=False, trial_start_date=None, trial_end_date=None,
        subscription_plan="DEMO", subscription_status="ACTIVE",
        subscription_start_date=today, subscription_expiry_date=today + timedelta(days=3650),
        setup_completed=True, setup_completion_percentage=100,
    )
    if society is None:
        society = Society(**fields)
        db.add(society)
        db.flush()
        print(f"  [+] Society: {DEMO_NAME} ({DEMO_CODE})")
    else:
        for k, v in fields.items():          # keep an existing demo society active and complete
            setattr(society, k, v)
        db.flush()
        print(f"  [=] Society already there: {DEMO_NAME}")
    return society


def _roles(db: Session) -> dict:
    roles = {}
    for name, description in EXTENDED_DEFAULT_ROLES:
        role = db.query(Role).filter(Role.name == name).first()
        if role is None:
            role = Role(name=name, description=description)
            db.add(role)
            db.flush()
        roles[name] = role
    return roles


def _login(db: Session, society: Society, roles: dict, email: str, name: str, role_name: str, phone=None,
           reset_password: bool = False) -> User:
    user = db.query(User).filter(User.email == email).first()
    if user is None:
        user = User(email=email, full_name=name, phone=phone, society_id=society.id,
                    hashed_password=hash_password(DEMO_PASSWORD), status=UserStatus.ACTIVE,
                    must_change_password=False, terms_accepted=True, setup_completed=True)
        db.add(user)
        db.flush()
        db.add(UserRole(user_id=user.id, role_id=roles[role_name].id))
        print(f"  [+] Login: {email}  ({role_name})")
    else:
        if user.society_id != society.id:
            raise SystemExit(f"{email} already belongs to another society; refusing to touch it.")
        user.status = UserStatus.ACTIVE
        user.is_active = True
        user.must_change_password = False
        if reset_password:
            user.hashed_password = hash_password(DEMO_PASSWORD)
        db.flush()
        print(f"  [=] Login already there: {email}" + ("  (password reset)" if reset_password else ""))
    return user


# ── Sample activity: complaints, notices, billing ────────────────────────────
# All of it goes through the same services the screens use, so statuses, history, bill and receipt numbers and the
# ledger postings are exactly what real use produces.

# (title, description, category, priority, reported by "resident" (flat A101) or a flat number, days ago, path)
COMPLAINTS = [
    ("Water leakage in bathroom ceiling", "Water is dripping from the ceiling of the master bathroom since two days.",
     "plumbing", "high", "resident", 2, ["in_progress"]),
    ("Lift not working in Wing B", "The left lift in Wing B has been stuck at the 2nd floor since morning.",
     "lift", "critical", "B102", 1, ["in_progress"]),
    ("Street light near main gate not working", "The light near the main gate is off, the entrance is dark at night.",
     "electrical", "medium", "resident", 6, ["in_progress", "resolved"]),
    ("Garbage not collected from Wing C", "Wet and dry garbage has not been collected from the Wing C floors for a day.",
     "housekeeping", "medium", "C101", 9, ["in_progress", "resolved", "closed"]),
    ("Outside vehicle parked in my slot", "An unknown car is parked in my allotted slot every evening.",
     "parking", "low", "A201", 3, []),
    ("CCTV blind spot at Wing A parking", "The camera at the Wing A parking does not cover the two-wheeler area.",
     "security", "high", "A102", 4, []),
    ("Low water pressure on upper floors", "Water pressure on the 3rd and 4th floors is very low in the morning.",
     "water", "medium", "B201", 12, ["in_progress", "resolved"]),
    ("Clubhouse air conditioner not cooling", "The AC in the clubhouse hall is running but not cooling.",
     "amenities", "medium", "C102", 5, []),
    ("Loud music late at night", "Loud music from a nearby building until 1 am.",
     "other", "low", "B101", 15, ["rejected"]),
    ("Frequent power fluctuation in Wing A", "Lights flicker many times a day in Wing A.",
     "electrical", "high", "A101", 20, ["in_progress", "resolved", "closed"]),
]

NOTICES = [   # (title, content, category, priority, ack required, days until it expires or None, publish)
    ("Annual General Meeting", "The Annual General Meeting is on the last Sunday of this month at 11 am in the clubhouse. "
     "Agenda: accounts, budget, committee elections. Please attend.", "general", "high", True, 20, True),
    ("Water supply shutdown on Saturday", "Water supply will be off from 10 am to 3 pm on Saturday for tank cleaning. "
     "Please store water in advance.", "water_shutdown", "urgent", False, 6, True),
    ("Maintenance dues reminder", "Maintenance for the current month is due. Please pay by the due date on your bill "
     "to avoid interest. UPI, cheque and bank transfer are accepted.", "finance", "high", False, 25, True),
    ("New Year celebration in the clubhouse", "Join us for the New Year evening in the clubhouse lawn from 8 pm. "
     "Families welcome, snacks provided.", "events", "normal", False, 25, True),
    ("Lift annual maintenance", "The lifts will be serviced one wing at a time next week. Each lift will be out of use "
     "for about two hours.", "maintenance", "normal", False, 10, True),
    ("Parking rules reminder", "Please park only in your allotted slot and keep the driveway clear. Visitor vehicles "
     "use the visitor bay.", "parking", "normal", True, None, True),
    ("Terrace waterproofing schedule", "Draft: waterproofing of the terrace will start after the quotation is approved.",
     "maintenance", "low", False, None, False),
]

CHARGES = [   # (type, name, amount per flat per month)
    ("maintenance", "Maintenance Charges", "2500.00"),
    ("sinking_fund", "Sinking Fund", "300.00"),
    ("repair_fund", "Repair Fund", "200.00"),
    ("water", "Water Charges", "250.00"),
]


def _months_back(today: date, n: int) -> date:
    """First day of the month n months before this one."""
    y, m = today.year, today.month - n
    while m < 1:
        y, m = y - 1, m + 12
    return date(y, m, 1)


def _seed_complaints(db: Session, society: Society, users: dict, flats: dict) -> None:
    from app.modules.complaint.models.complaint import Complaint, ComplaintCategory, ComplaintPriority, ComplaintStatus
    from app.modules.complaint.schemas.complaint import (
        CommentCreate, ComplaintCreate, ComplaintStatusUpdateRequest)
    from app.modules.complaint.services.complaint_service import ComplaintService

    if db.query(Complaint).filter(Complaint.society_id == society.id).count():
        print("  [=] Complaints already there")
        return
    svc, manager, admin = ComplaintService(db), users["manager"], users["admin"]
    for title, text, cat, prio, who, days_ago, path in COMPLAINTS:
        data = ComplaintCreate(title=title, description=text, category=ComplaintCategory(cat),
                               priority=ComplaintPriority(prio), society_id=society.id,
                               flat_id=None if who == "resident" else flats[who].id)
        c = svc.create_complaint(data, users["resident"] if who == "resident" else admin)
        for status in path:
            if status == "resolved":
                body = ComplaintStatusUpdateRequest(status=ComplaintStatus.RESOLVED, resolution_notes="Fixed by the technical team and checked.")
            elif status == "rejected":
                body = ComplaintStatusUpdateRequest(status=ComplaintStatus.REJECTED,
                                                    rejection_reason="Not a society matter; please speak to the neighbour or the police helpline.")
            else:
                body = ComplaintStatusUpdateRequest(status=ComplaintStatus(status), notes="Work started")
            svc.update_status(c.id, body, admin if status == "rejected" else manager)
        if path and path[-1] == "in_progress":
            svc.add_comment(c.id, CommentCreate(body="Technician has been informed and will visit today."), manager)
        c = db.get(Complaint, c.id)
        c.created_at = datetime.utcnow() - timedelta(days=days_ago)
        db.commit()
    print(f"  [+] {len(COMPLAINTS)} complaints")


def _seed_notices(db: Session, society: Society, users: dict) -> None:
    from app.modules.notice.models.notice import AudienceType, Notice, NoticeCategory, NoticePriority
    from app.modules.notice.services.notice_service import NoticeService

    if db.query(Notice).filter(Notice.society_id == society.id).count():
        print("  [=] Notices already there")
        return
    svc, admin = NoticeService(db), users["admin"]
    for title, content, cat, prio, ack, expires_in, publish in NOTICES:
        n = svc.create_notice({
            "society_id": society.id, "title": title, "content": content, "category": NoticeCategory(cat),
            "priority": NoticePriority(prio), "audience_type": AudienceType.ALL_RESIDENTS,
            "acknowledgement_required": ack,
            "expiry_date": datetime.utcnow() + timedelta(days=expires_in) if expires_in else None,
        }, admin)
        if publish:
            svc.publish_notice(n.id, admin)
    print(f"  [+] {len(NOTICES)} notices ({sum(1 for n in NOTICES if n[-1])} published, the rest drafts)")


def _seed_billing(db: Session, society: Society, users: dict) -> None:
    from app.modules.billing.models.billing import (
        BillStatus, BillingCycle, ChargeBasis, MaintenanceChargeConfig, PaymentMode)
    from app.modules.billing.services.billing_service import BillingService

    if db.query(BillingCycle).filter(BillingCycle.society_id == society.id).count():
        print("  [=] Billing cycles already there")
        return
    svc, manager = BillingService(db), users["manager"]
    if not db.query(MaintenanceChargeConfig).filter(MaintenanceChargeConfig.society_id == society.id).count():
        for ctype, name, amount in CHARGES:
            svc.create_charge_config({"society_id": society.id, "charge_type": ctype, "name": name,
                                      "default_amount": Decimal(amount), "tax_percent": Decimal("0"),
                                      "basis": ChargeBasis.FIXED}, manager)
    today = date.today()
    modes = [PaymentMode.UPI, PaymentMode.CASH, PaymentMode.BANK_TRANSFER, PaymentMode.CHEQUE, PaymentMode.UPI]
    paid_share = {2: 0.9, 1: 0.7, 0: 0.35}          # oldest cycle mostly collected, the current one just started
    for back in (2, 1, 0):                            # oldest first, so later bills carry the earlier arrears
        start = _months_back(today, back)
        end = date(start.year, start.month, calendar.monthrange(start.year, start.month)[1])
        cycle = svc.create_cycle({"society_id": society.id, "name": f"{start:%b %Y} Maintenance", "cycle_start": start,
                                  "cycle_end": end, "due_date": start + timedelta(days=20 if back == 0 else 10)}, manager)
        svc.generate_bills_for_cycle(cycle.id, manager)
        svc.issue_all_bills(cycle.id, manager)
        bills = sorted((b for b in svc.list_cycle_bills(cycle.id) if b.bill_status == BillStatus.ISSUED),
                       key=lambda b: b.invoice_number or "")
        for i, bill in enumerate(bills):
            if (i % 10) >= paid_share[back] * 10:
                continue                              # left unpaid: shows in dues and defaulters
            amount = bill.outstanding if i % 7 else (bill.outstanding / 2).quantize(Decimal("0.01"))   # an odd one is part-paid
            when = min(today, start + timedelta(days=2 + i % 8))
            mode = modes[i % len(modes)]
            svc.record_payment({"bill_id": bill.id, "amount": amount, "payment_date": when, "payment_mode": mode,
                                "transaction_ref": f"DEMO{start:%y%m}{i:03d}" if mode != PaymentMode.CASH else None,
                                "notes": "Demo payment"}, manager)
        print(f"  [+] {cycle.name}: {len(bills)} bills, {sum(1 for i in range(len(bills)) if (i % 10) < paid_share[back] * 10)} paid")


def run(reset_passwords: bool = False) -> None:
    from app.db.session import get_session_factory
    db = get_session_factory()()
    try:
        print(f"\nAR Society ERP - demo society ({DEMO_NAME})\n" + "=" * 56)
        society = _get_society(db)
        roles = _roles(db)

        # Same defaults a real registration gets: chart of accounts, maintenance elements, designations, shifts.
        seed_society_defaults(db, society.id)
        OnboardingService(db)._create_default_designations_and_shifts(society)

        print("\nLogins")
        users = {}
        for prefix, name, role_name in DEMO_LOGINS:
            phone = "9001001001" if prefix == "resident" else None
            users[prefix] = _login(db, society, roles, demo_email(prefix), name, role_name, phone, reset_passwords)

        print("\nWings and flats")
        wings, flats = [], {}
        for code in ("A", "B", "C"):
            wing = db.query(Wing).filter(Wing.society_id == society.id, Wing.code == code, Wing.is_active == True).first()  # noqa: E712
            if wing is None:
                wing = Wing(society_id=society.id, name=f"Wing {code}", code=code, total_floors=4)
                db.add(wing)
                db.flush()
            wings.append(wing)
            for floor in (1, 2, 3, 4):
                for unit in (1, 2):
                    number = f"{code}{floor}0{unit}"
                    flat = db.query(Flat).filter(Flat.wing_id == wing.id, Flat.flat_number == number).first()
                    if flat is None:
                        flat = Flat(wing_id=wing.id, flat_number=number, floor=floor,
                                    flat_type=FlatType.TWO_BHK if unit == 1 else FlatType.THREE_BHK,
                                    area_sqft=850.0 if unit == 1 else 1150.0,
                                    occupancy_status=OccupancyStatus.OWNER_OCCUPIED if floor <= 3 else OccupancyStatus.VACANT)
                        db.add(flat)
                        db.flush()
                    flats[number] = flat
        print(f"  {len(wings)} wings, {len(flats)} flats")

        print("\nResidents and vehicles")
        for i, (name, mobile, number) in enumerate(RESIDENTS):
            flat = flats[number]
            if db.query(Resident).filter(Resident.flat_id == flat.id).first() is None:
                user_id = users["resident"].id if mobile == "9001001001" else None
                db.add(Resident(flat_id=flat.id, user_id=user_id, full_name=name, phone=mobile,
                                email=f"{name.split()[0].lower()}@{DEMO_DOMAIN}", resident_type=ResidentType.OWNER,
                                is_primary=True, move_in_date=date.today() - timedelta(days=365), kyc_verified=True))
                db.flush()
                print(f"  [+] {name} -> {number}")
            plate = f"MH01DM{1000 + i}"
            if db.query(Vehicle).filter(Vehicle.vehicle_number == plate).first() is None:
                db.add(Vehicle(society_id=society.id, flat_id=flat.id, vehicle_number=plate,
                               vehicle_type=VehicleType.CAR if i % 2 == 0 else VehicleType.MOTORCYCLE,
                               make="Maruti" if i % 2 == 0 else "Hero", model="Swift" if i % 2 == 0 else "Splendor",
                               color="White", registered_by=users["admin"].id))

        print("\nStaff")
        shift = db.query(StaffShift).filter(StaffShift.society_id == society.id, StaffShift.name == "Morning Shift").first()
        for code, name, mobile, dept in STAFF:
            if db.query(Staff).filter(Staff.society_id == society.id, Staff.employee_code == code).first() is None:
                db.add(Staff(society_id=society.id, employee_code=code, full_name=name, mobile=mobile, department=dept,
                             shift_id=shift.id if shift else None, status=StaffStatus.ACTIVE,
                             joining_date=date.today() - timedelta(days=180)))
                print(f"  [+] {name} ({dept.value})")
        db.commit()

        print("\nComplaints, notices and billing")
        _seed_complaints(db, society, users, flats)
        _seed_notices(db, society, users)
        _seed_billing(db, society, users)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    print("\nDemo ready. Sign in with:")
    print("-" * 56)
    for prefix, _name, role_name in DEMO_LOGINS:
        print(f"  {role_name:<22} {demo_email(prefix):<26} {DEMO_PASSWORD}")
    print("-" * 56)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Create or top up the demo society.")
    ap.add_argument("--reset-passwords", action="store_true", help="set every demo login back to the demo password")
    run(ap.parse_args(argv).reset_passwords)
    return 0


if __name__ == "__main__":
    sys.exit(main())
