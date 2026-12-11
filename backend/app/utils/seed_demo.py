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

from datetime import date, timedelta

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
