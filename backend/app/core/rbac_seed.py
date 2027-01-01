"""
Canonical seed data + auto-provisioning for the dynamic RBAC permission
matrix (Permission / RolePermission).

Each permission code corresponds 1:1 to a guard function in
app.core.dependencies (require_<code>). PERMISSION_ROLE_GRANTS reproduces,
EXACTLY, the role grants the old hardcoded _ROLES_* tuples in
dependencies.py used to encode before the guards became DB-driven — so
seeding this data changes zero access-control behavior until an Admin
edits the matrix via the Permission Matrix screen.

The after_insert listener below means every Role row — however and
wherever it's created (onboarding, the dev seed script, a test's
make_user() helper) — is automatically granted the permissions a canonical
role of that name has always implicitly had. Non-canonical role names get
no grants, matching the pre-dynamic-RBAC behavior where such names never
matched any _ROLES_* tuple either.
"""
from sqlalchemy import event, select
from app.models.role import Role
from app.models.permission import Permission, RolePermission
from app.models.form import Form, RoleForm
from app.models.rbac.grant_events import GrantEvent, GrantEventType

PERMISSION_DEFINITIONS = [
    ("admin",            "Admin",                "Full society/platform administration"),
    ("admin_committee",  "Admin + Committee",     "Admin plus all committee roles"),
    ("manager_above",    "Manager and above",     "Admin, committee, and manager"),
    ("supervisor_above", "Supervisor and above",  "Manager-and-above plus department supervisors"),
    ("any_staff",        "Any Staff",             "Supervisor-and-above plus all staff roles"),
    ("security",         "Security",              "Admin, committee, manager, and the security department only"),
    ("any_member",       "Any Member",            "Everyone, including residents and tenants"),
    # The accounts data-entry person: enters vouchers and the cheque and FD registers, and can view the books, vendor
    # bills and the bank reconciliation. Cannot approve, reject, cancel, reverse, post a vendor payment, match or clear a
    # bank row, close a year or change the chart or settings. Every voucher they enter waits for the Committee
    # Treasurer. Granted to the standard role "Accounts Entry", which every society has.
    ("accounts_entry",   "Accounts data entry",   "Enter vouchers and view the books; entries wait for the Treasurer to approve"),
    # Developer maintenance advance (Accounts). View and the import/verify steps are for the people who run the books
    # day to day; approving, posting, recording a recovery, allocating it and reversing are kept to the Admin and the
    # committee, so the person who imports the data is not the one who approves and posts it.
    # Shifting charges (a tenant moving out of or into a flat). A flat's owner asks for their own flat without any of
    # these; nobody approves a request they made.
    ("shifting_view",                "View shifting charges",         "See the society's shifting requests and collections"),
    ("shifting_create",              "Make shifting requests",        "Make and withdraw shifting requests for any flat"),
    ("shifting_approve",             "Approve shifting requests",     "Approve or reject shifting requests made by others"),
    ("shifting_collect",             "Collect shifting charges",      "Record the payment and issue the receipt"),
    ("shifting_cancel",              "Cancel shifting receipts",      "Cancel a shifting receipt and reverse its voucher"),
    ("view_developer_advance",       "View developer advance",        "See the developer advance register, recoveries and reports"),
    ("import_developer_advance",     "Import developer advance",      "Import developer advance records and submit them for approval"),
    ("verify_developer_advance",     "Verify developer advance",      "Verify advance records against their supporting documents"),
    ("approve_developer_advance",    "Approve developer advance",     "Approve or reject a migration batch; authorise a developer settlement"),
    ("post_developer_advance",       "Post developer advance",        "Post the opening vouchers of an approved batch"),
    ("view_advance_adjustments",     "View advance adjustments",      "See bills settled against a developer advance"),
    ("record_developer_recovery",    "Record developer recovery",     "Record money received from the developer"),
    ("allocate_developer_recovery",  "Allocate developer recovery",   "Allocate a developer recovery to flats"),
    ("reverse_developer_advance",    "Reverse developer advance",     "Reverse advance records, adjustments and recoveries"),
]

_PLATFORM    = ("Platform Admin",)
_SOCIETY     = ("Society Admin",)
_COMMITTEE   = ("Committee Chairman", "Committee Secretary", "Committee Treasurer", "Committee Member")
_MANAGER     = ("Manager",)
_SUPERVISORS = ("Security Supervisor", "Housekeeping Supervisor", "Technical Supervisor")
_STAFF       = ("Security Staff", "Housekeeping Staff", "Technical Staff", "Gym Trainer")
_RESIDENTS   = ("Resident", "Tenant")
# The accounts data-entry role every society gets: enters vouchers and the cheque and FD registers, views the books, and
# has its entries approved by the Committee Treasurer. See `accounts_entry` above.
_ACCOUNTS_ENTRY = ("Accounts Entry",)

PERMISSION_ROLE_GRANTS = {
    "admin":            (*_PLATFORM, *_SOCIETY),
    "admin_committee":  (*_PLATFORM, *_SOCIETY, *_COMMITTEE),
    "manager_above":    (*_PLATFORM, *_SOCIETY, *_COMMITTEE, *_MANAGER),
    "supervisor_above": (*_PLATFORM, *_SOCIETY, *_COMMITTEE, *_MANAGER, *_SUPERVISORS),
    "any_staff":        (*_PLATFORM, *_SOCIETY, *_COMMITTEE, *_MANAGER, *_SUPERVISORS, *_STAFF),
    "security":         (*_PLATFORM, *_SOCIETY, *_COMMITTEE, *_MANAGER, "Security Supervisor", "Security Staff"),
    "any_member":       (*_PLATFORM, *_SOCIETY, *_COMMITTEE, *_MANAGER, *_SUPERVISORS, *_STAFF, *_RESIDENTS, *_ACCOUNTS_ENTRY),
    "accounts_entry":   _ACCOUNTS_ENTRY,
    "shifting_view":    (*_PLATFORM, *_SOCIETY, *_COMMITTEE, *_MANAGER),
    "shifting_create":  (*_PLATFORM, *_SOCIETY, *_COMMITTEE, *_MANAGER),
    "shifting_approve": (*_PLATFORM, *_SOCIETY, "Committee Chairman", "Committee Secretary", "Committee Treasurer"),
    "shifting_collect": (*_PLATFORM, *_SOCIETY, "Committee Treasurer", *_MANAGER),
    "shifting_cancel":  (*_PLATFORM, *_SOCIETY, *_COMMITTEE),
    "view_developer_advance":      (*_PLATFORM, *_SOCIETY, *_COMMITTEE, *_MANAGER),
    "import_developer_advance":    (*_PLATFORM, *_SOCIETY, *_COMMITTEE, *_MANAGER),
    "verify_developer_advance":    (*_PLATFORM, *_SOCIETY, *_COMMITTEE, *_MANAGER),
    "approve_developer_advance":   (*_PLATFORM, *_SOCIETY, *_COMMITTEE),
    "post_developer_advance":      (*_PLATFORM, *_SOCIETY, *_COMMITTEE),
    "view_advance_adjustments":    (*_PLATFORM, *_SOCIETY, *_COMMITTEE, *_MANAGER),
    "record_developer_recovery":   (*_PLATFORM, *_SOCIETY, *_COMMITTEE),
    "allocate_developer_recovery": (*_PLATFORM, *_SOCIETY, *_COMMITTEE),
    "reverse_developer_advance":   (*_PLATFORM, *_SOCIETY, *_COMMITTEE),
}


def default_role_permission_codes() -> dict:
    """{role_name: [permission_code, ...]} derived from PERMISSION_ROLE_GRANTS."""
    result: dict = {}
    for code, roles in PERMISSION_ROLE_GRANTS.items():
        for role_name in roles:
            result.setdefault(role_name, []).append(code)
    return result


def seed_permission_definitions(connection) -> None:
    """Idempotently insert the canonical Permission rows. Safe to call
    against a bare/empty permissions table — e.g. the pytest SQLite
    bootstrap, which builds schema straight from the models rather than
    running Alembic migrations."""
    table = Permission.__table__
    existing = {row.code for row in connection.execute(select(table.c.code))}
    missing = [
        {"code": code, "name": name, "description": desc}
        for code, name, desc in PERMISSION_DEFINITIONS
        if code not in existing
    ]
    if missing:
        connection.execute(table.insert(), missing)


@event.listens_for(Role, "after_insert")
def _autogrant_default_permissions(mapper, connection, target: Role) -> None:
    codes = default_role_permission_codes().get(target.name)
    if not codes:
        return

    perm_table = Permission.__table__
    perm_ids = [
        row.id for row in connection.execute(
            select(perm_table.c.id).where(perm_table.c.code.in_(codes))
        )
    ]
    if not perm_ids:
        return  # permissions table not seeded yet

    # One event per role, not per permission: see the matching note on the Increment 5 backfill migration.
    event_table = GrantEvent.__table__
    event_result = connection.execute(
        event_table.insert(),
        {"event_type": GrantEventType.ROLE_DEFAULT.value, "role_id": target.id},
    )
    event_id = event_result.inserted_primary_key[0]

    rp_table = RolePermission.__table__
    connection.execute(
        rp_table.insert(),
        [{"role_id": target.id, "permission_id": pid, "originating_grant_event_id": event_id} for pid in perm_ids],
    )


# ── Forms (top-level navigable screens) matrix ───────────────────────────────
#
# A second, independent matrix from the permission tiers above: which
# top-level screens (the mobile drawer's navigation items) a role can see.
# FORM_ROLE_GRANTS reproduces, EXACTLY, the boolean logic
# _visibleMenuItems() in mobile/lib/features/dashboard/role_dashboards.dart
# used to hardcode (isAdmin / isAdminOrCommittee / isSecurity / isStaff /
# isResident, as defined in UserEntity — note these use the SAME literal
# role-name / substring checks the Dart code used, including their existing
# gaps: "Platform Admin" never matched isAdmin's exact-string check, and
# "Manager"/"Gym Trainer" never matched isStaff's "Staff"/"Supervisor"
# substring check, so those roles see nothing gated by default here either.
# An Admin can now close those gaps from the Forms Matrix screen without a
# code change.

FORM_DEFINITIONS = [
    ("residents",                 "Residents",                 "Resident master records"),
    ("tenants",                   "Tenants",                   "Tenant master records"),
    ("shops",                     "Shops",                     "Shop master: owners, possession dates and electricity meters; bulk import"),
    ("share_register",            "Share Register",            "Share certificates, the share ledger and members' nominees"),
    ("transfers",                 "Transfers & NOC",           "Flat transfer applications, NOCs and transfer fees"),
    ("agm_manager",               "AGM & Notices",             "Meeting notices, dispatch tracking, proxies and quorum"),
    ("payroll",                   "Payroll",                   "Monthly salary calculation, payslips, advances and the payment register"),
    ("structural_audit",          "Structural Audit",          "Structural audits, their category and the repairs they call for"),
    ("special_levy",              "Special Levy",              "Work out a special levy for major repairs and share it over the flats"),
    ("fd_register",               "FD Register",               "Fixed deposits held, their interest, tax deducted and maturity dates"),
    ("cheque_register",           "Cheque Register",           "Cheque books, cheques issued and received, deposits, bounces and stale cheques"),
    ("dues_recovery",             "Dues Recovery",             "Send first and final dues notices and agree instalment plans with defaulting members"),
    ("automation",                "Automatic tasks",           "Switch reminders and alerts on or off; see what ran and run one now"),
    ("manager_checklist",         "Manager's Checklist",       "The manager's daily work: routine by assets and staff, what needs attention, and statutory dates"),
    ("meetings",                  "Meetings",                  "Meetings, agendas, minutes and resolutions"),
    ("polls",                     "Polls",                     "Polls and voting, one vote per flat"),
    ("documents",                 "Documents",                 "The society's documents: bye-laws, minutes, audit reports"),
    ("certificates",              "Certificates & NOC",        "Requests for NOCs and certificates, with approval and PDF"),
    ("parcels",                   "Parcels",                   "Parcels and deliveries left at the gate"),
    ("domestic_help",             "Domestic help",             "Register of maids, cooks and drivers, with passes and gate entries"),
    ("users_roles",               "Users & Roles",              "User account and role assignment management"),
    ("permission_matrix",         "Permission Matrix",          "Edit which access tiers each role is granted"),
    ("forms_matrix",              "Forms Matrix",                "Edit which navigation screens each role is granted"),
    ("society_settings",          "Society Settings",           "Society profile and configuration"),
    ("visitors",                  "Visitors",                   "Visitor log and approvals"),
    ("complaints",                "Complaints",                 "Complaint tracking"),
    ("edit_my_info",              "Edit My Info",                "Resident self-service profile edit request"),
    ("pending_resident_changes",  "Pending Resident Changes",   "Review queue for resident self-service edits"),
    ("staff",                     "Staff",                      "Staff master records, duties, and attendance"),
    ("parking_management",        "Parking Management",        "Parking zones, slots, and allocations"),
    ("setup_wizard",              "Setup Wizard",                "Society structure setup wizard"),
    ("checklist_templates",       "Checklist Templates",        "Department-scoped reusable duty checklists"),
    ("online_payments",           "Online Payments",            "Resident payment screenshots captured for bank reconciliation"),
    ("bank_reconciliation",       "Bank Reconciliation",        "Import bank statements and match them against pending payments"),
    ("vendor_bills",              "Vendor Bills",               "Vendor invoices and payments made against them"),
    ("vendors",                   "Vendors & Work",             "Quotations, work orders and annual contracts, sanctioned as the bye-laws require"),
    ("vendor_master",             "Vendor Master",              "The society's vendors: type, PAN, GSTIN, bank details and TDS section; import from Excel; TDS review"),
    ("maintenance_billing",       "Maintenance Billing",        "Charge heads, billing cycles, and generating/issuing flat maintenance bills"),
    ("my_bills",                  "My Bills",                   "Resident view of their own flat's maintenance bills"),
    ("shifting",                  "Shifting Charges",           "Move-in and move-out requests, collection, register and settings"),
    ("my_shifting",               "My Shifting",                "An owner's shifting requests and receipts"),
    ("maintenance_elements",      "Maintenance Elements",       "Master list of maintenance elements charge heads are created from"),
    ("accounts",                  "Accounts",                   "Chart of accounts, vouchers, cash and bank books, and ledgers"),
    ("defaulters",                "Defaulters",                 "Members' dues aged by how long they are outstanding, defaulters and reminders"),
    ("notices",                   "Notices",                    "Notice board: notices for the society, acknowledgements and emergency alerts"),
    ("assets",                    "Assets",                     "Society-owned assets (lifts, pumps, ACs, generators): warranty, service schedule and history"),
    ("inventory",                 "Stores",                     "Consumable stock, stock in, issue to staff and return"),
    ("lights_check",              "Lights check",               "Monthly check of the common tube lights on each floor and the spot lights in each flat; replace what is not working"),
    ("gym_desk",                  "Gym attendance",             "The gym's attendance book: tick the members of a flat in and out, see who is inside now, and the weekly and monthly report"),
    ("amenities",                 "Amenities",                  "Clubhouse, gym, pool and hall: book a time, rules, prices, closed dates and approvals"),
    ("platform_admin",            "Platform Console",           "Every society on the platform: trials, plans, suspension, limits and the record of what was done"),
]

_ADMIN_OR_COMMITTEE_ROLES = (
    "Society Admin", "Committee Chairman", "Committee Secretary",
    "Committee Treasurer", "Committee Member",
)
_ADMIN_ONLY_ROLES = ("Society Admin",)
_SECURITY_DASH_ROLES = ("Security Supervisor", "Security Staff")
_STAFF_DASH_ROLES = (
    "Security Supervisor", "Housekeeping Supervisor", "Technical Supervisor",
    "Security Staff", "Housekeeping Staff", "Technical Staff",
)
_RESIDENT_ONLY_ROLE = ("Resident",)
# All 16 canonical roles — reuses the tuples already defined above for the
# permission-tier matrix rather than re-listing or importing them, so the
# two matrices can't drift out of sync with EXTENDED_DEFAULT_ROLES.
_ALL_CANONICAL_ROLES = (
    *_PLATFORM, *_SOCIETY, *_COMMITTEE, *_MANAGER,
    *_SUPERVISORS, *_STAFF, *_RESIDENTS,
)
# "Accounts Entry" is an office role, not a flat dweller: it gets the society-wide screens below, not Visitors, Parcels,
# Daily help, Complaints, Amenities, Polls or Certificates, which are about living in a flat.
_ALL_WITH_ACCOUNTS_ENTRY = (*_ALL_CANONICAL_ROLES, *_ACCOUNTS_ENTRY)

FORM_ROLE_GRANTS = {
    "residents":                _ADMIN_OR_COMMITTEE_ROLES,
    "tenants":                  _ADMIN_OR_COMMITTEE_ROLES,
    "shops":                    _ADMIN_OR_COMMITTEE_ROLES,
    "share_register":           _ADMIN_OR_COMMITTEE_ROLES,
    "transfers":                _ADMIN_OR_COMMITTEE_ROLES,
    "agm_manager":              _ADMIN_OR_COMMITTEE_ROLES,
    "payroll":                  _ADMIN_OR_COMMITTEE_ROLES,
    "structural_audit":         _ADMIN_OR_COMMITTEE_ROLES,
    "special_levy":             _ADMIN_OR_COMMITTEE_ROLES,
    "dues_recovery":            _ADMIN_OR_COMMITTEE_ROLES,
    "fd_register":              tuple(sorted(set(_ADMIN_OR_COMMITTEE_ROLES) | set(_ACCOUNTS_ENTRY))),
    "cheque_register":          tuple(sorted(set(_ADMIN_OR_COMMITTEE_ROLES) | set(_ACCOUNTS_ENTRY))),
    "automation":               _ADMIN_OR_COMMITTEE_ROLES,
    "manager_checklist":        tuple(sorted(set(_ADMIN_OR_COMMITTEE_ROLES) | set(_MANAGER))),
    "meetings":                 _ALL_WITH_ACCOUNTS_ENTRY,
    "polls":                    _ALL_CANONICAL_ROLES,
    "documents":                _ALL_WITH_ACCOUNTS_ENTRY,
    "certificates":             _ALL_CANONICAL_ROLES,
    "parcels":                  _ALL_CANONICAL_ROLES,
    "domestic_help":            _ALL_CANONICAL_ROLES,
    "users_roles":              _ADMIN_ONLY_ROLES,
    "permission_matrix":        _ADMIN_ONLY_ROLES,
    "forms_matrix":             _ADMIN_ONLY_ROLES,
    "society_settings":         _ADMIN_OR_COMMITTEE_ROLES,
    "visitors":                 _ALL_CANONICAL_ROLES,
    "complaints":                _ALL_CANONICAL_ROLES,
    "edit_my_info":             _RESIDENT_ONLY_ROLE,
    "pending_resident_changes": _ADMIN_OR_COMMITTEE_ROLES,
    "staff":                    tuple(sorted(set(_ADMIN_OR_COMMITTEE_ROLES) | set(_SECURITY_DASH_ROLES) | set(_STAFF_DASH_ROLES) | set(_MANAGER))),
    "parking_management":       _ADMIN_OR_COMMITTEE_ROLES,
    "setup_wizard":             _ADMIN_OR_COMMITTEE_ROLES,
    "checklist_templates":      tuple(sorted(set(_ADMIN_OR_COMMITTEE_ROLES) | set(_MANAGER))),
    "online_payments":          tuple(sorted(set(_ADMIN_OR_COMMITTEE_ROLES) | set(_MANAGER))),
    "bank_reconciliation":      tuple(sorted(set(_ADMIN_OR_COMMITTEE_ROLES) | set(_MANAGER) | set(_ACCOUNTS_ENTRY))),
    "vendor_bills":             tuple(sorted(set(_ADMIN_OR_COMMITTEE_ROLES) | set(_MANAGER) | set(_ACCOUNTS_ENTRY))),
    "vendors":                  tuple(sorted(set(_ADMIN_OR_COMMITTEE_ROLES) | set(_MANAGER))),
    "vendor_master":            tuple(sorted(set(_ADMIN_OR_COMMITTEE_ROLES) | set(_MANAGER))),
    "maintenance_billing":      tuple(sorted(set(_ADMIN_OR_COMMITTEE_ROLES) | set(_MANAGER))),
    "my_bills":                 _RESIDENT_ONLY_ROLE,
    "shifting":                 tuple(sorted(set(_ADMIN_OR_COMMITTEE_ROLES) | set(_MANAGER))),
    "my_shifting":              _RESIDENT_ONLY_ROLE,
    "maintenance_elements":     tuple(sorted(set(_ADMIN_OR_COMMITTEE_ROLES) | set(_MANAGER))),
    "accounts":                 tuple(sorted(set(_ADMIN_OR_COMMITTEE_ROLES) | set(_MANAGER) | set(_ACCOUNTS_ENTRY))),
    "defaulters":               tuple(sorted(set(_ADMIN_OR_COMMITTEE_ROLES) | set(_MANAGER))),
    "notices":                  _ALL_WITH_ACCOUNTS_ENTRY,
    "assets":                   tuple(sorted(set(_ADMIN_OR_COMMITTEE_ROLES) | set(_MANAGER))),
    "inventory":                tuple(sorted(set(_ADMIN_OR_COMMITTEE_ROLES) | set(_MANAGER))),
    "lights_check":             tuple(sorted(set(_ADMIN_OR_COMMITTEE_ROLES) | set(_MANAGER) | {"Technical Supervisor", "Technical Staff"})),
    "gym_desk":                 tuple(sorted(set(_ADMIN_OR_COMMITTEE_ROLES) | set(_MANAGER) | {"Gym Trainer"})),
    "amenities":                _ALL_CANONICAL_ROLES,
    "platform_admin":           _PLATFORM,
}


def default_role_form_codes() -> dict:
    """{role_name: [form_code, ...]} derived from FORM_ROLE_GRANTS."""
    result: dict = {}
    for code, roles in FORM_ROLE_GRANTS.items():
        for role_name in roles:
            result.setdefault(role_name, []).append(code)
    return result


def seed_form_definitions(connection) -> None:
    """Idempotently insert the canonical Form rows (mirrors
    seed_permission_definitions — see its docstring)."""
    table = Form.__table__
    existing = {row.code for row in connection.execute(select(table.c.code))}
    missing = [
        {"code": code, "name": name, "description": desc}
        for code, name, desc in FORM_DEFINITIONS
        if code not in existing
    ]
    if missing:
        connection.execute(table.insert(), missing)


@event.listens_for(Role, "after_insert")
def _autogrant_default_forms(mapper, connection, target: Role) -> None:
    codes = default_role_form_codes().get(target.name)
    if not codes:
        return

    form_table = Form.__table__
    form_ids = [
        row.id for row in connection.execute(
            select(form_table.c.id).where(form_table.c.code.in_(codes))
        )
    ]
    if not form_ids:
        return  # forms table not seeded yet

    # One event per role, not per form: see the matching note on the Increment 5 backfill migration.
    event_table = GrantEvent.__table__
    event_result = connection.execute(
        event_table.insert(),
        {"event_type": GrantEventType.ROLE_DEFAULT.value, "role_id": target.id},
    )
    event_id = event_result.inserted_primary_key[0]

    rf_table = RoleForm.__table__
    connection.execute(
        rf_table.insert(),
        [{"role_id": target.id, "form_id": fid, "originating_grant_event_id": event_id} for fid in form_ids],
    )
