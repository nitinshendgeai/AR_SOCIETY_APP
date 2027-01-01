"""
Forms matrix — which top-level screens (mobile drawer items) a role sees.

A second, independent matrix from the permission tiers: confirms the
default grants reproduce the old hardcoded Dart isAdmin/isAdminOrCommittee/
isSecurity/isStaff/isResident drawer logic exactly, that an Admin can edit
a role's visible forms through the /roles/{role_id}/forms API and have the
change reflected immediately in /roles/forms/mine, and that non-admins
cannot edit the matrix (but can read their own granted forms).
"""
from app.core.rbac_seed import FORM_ROLE_GRANTS, default_role_form_codes
from app.models.role import Role
from tests.conftest import make_society, make_user, place_in


def test_default_grants_match_dashboard_logic(client, db):
    """For every canonical role, GET /roles/form-matrix must report exactly
    the form codes the old hardcoded Dart drawer logic granted it."""
    admin = make_user(db, "formsadmin1@rbac.com", role="Society Admin")

    for role_name in default_role_form_codes():
        make_user(db, f"{role_name.replace(' ', '').lower()}f@rbac.com", role=role_name)

    r = client.get("/api/v1/roles/form-matrix", headers=admin["headers"])
    assert r.status_code == 200, r.text
    matrix = {row["role_name"]: set(row["form_codes"]) for row in r.json()}

    assert "Platform Admin" not in matrix      # the platform team's role is never shown to a society
    for role_name, expected_codes in default_role_form_codes().items():
        if role_name == "Platform Admin":
            continue
        expected_codes = set(expected_codes) - {"platform_admin"}      # a society admin is never shown the console
        assert matrix.get(role_name) == set(expected_codes), (
            f"{role_name}: expected {sorted(expected_codes)}, got {sorted(matrix.get(role_name, []))}"
        )


def test_gaps_in_old_dashboard_logic_are_preserved_by_default():
    """Locks in the (known, pre-existing) gaps the old Dart boolean logic
    had, so the migration/seed doesn't silently "fix" behavior beyond what
    was asked — Platform Admin, Gym Trainer, and Tenant get only the two
    unconditional items (Visitors, Complaints); nothing gated by
    isAdmin/isAdminOrCommittee/isSecurity/isStaff/isResident (an Admin can
    grant them more explicitly via the Forms Matrix). (The Gym Trainer's gap was later closed by one screen, the gym's
    attendance book.) Manager's gap was
    later deliberately, partially closed: the FMC Manager is who records
    online payments, reconciles them against the bank statement, pays
    vendor bills, runs maintenance billing, manages the staff and keeps the
    books, so "online_payments", "bank_reconciliation", "vendor_bills",
    "maintenance_billing", "maintenance_elements", "staff",
    "checklist_templates", "accounts", "defaulters", "manager_checklist" and "vendors" (they prepare work orders
    and collect quotations for the committee to sanction) were added to Manager's default grants (see
    FORM_ROLE_GRANTS)."""
    codes_by_role = default_role_form_codes()
    assert set(codes_by_role.get("Platform Admin", [])) == {"visitors", "complaints", "notices", "amenities", "platform_admin", "meetings", "polls", "documents", "certificates", "parcels", "domestic_help"}
    baseline = {"visitors", "complaints", "notices", "amenities", "meetings", "polls", "documents", "certificates", "parcels", "domestic_help"}
    assert set(codes_by_role.get("Tenant", [])) == baseline, f"Tenant unexpectedly has default form grants: {codes_by_role.get('Tenant')}"
    # The Gym Trainer's gap was deliberately closed by exactly one screen: the gym's attendance book ("gym_desk").
    assert set(codes_by_role.get("Gym Trainer", [])) == baseline | {"gym_desk"}, (
        f"Gym Trainer's default form grants changed: {codes_by_role.get('Gym Trainer')}"
    )
    assert set(codes_by_role.get("Manager", [])) == {
        "visitors", "complaints", "notices", "online_payments", "bank_reconciliation", "vendor_bills",
        "maintenance_billing", "maintenance_elements", "staff", "checklist_templates", "accounts", "defaulters",
        "vendors", "vendor_master", "assets", "inventory", "lights_check", "manager_checklist", "amenities", "meetings", "polls", "documents", "certificates", "parcels", "domestic_help", "gym_desk", "shifting",
    }


def test_visitors_and_complaints_granted_to_every_role():
    codes_by_role = default_role_form_codes()
    for role_name, codes in codes_by_role.items():
        if role_name == "Accounts Entry":
            continue                # an office role: no flat-life screens (see test_new_society_defaults)
        assert "visitors" in codes
        assert "complaints" in codes


def test_list_forms_requires_admin(client, db):
    resident = make_user(db, "formsres1@rbac.com", role="Resident")
    r = client.get("/api/v1/roles/forms", headers=resident["headers"])
    assert r.status_code == 403


def test_list_forms_returns_all_definitions(client, db):
    admin = make_user(db, "formsadmin2@rbac.com", role="Society Admin")
    r = client.get("/api/v1/roles/forms", headers=admin["headers"])
    assert r.status_code == 200
    codes = {f["code"] for f in r.json()}
    assert codes == set(FORM_ROLE_GRANTS.keys()) - {"platform_admin"}      # kept from society admins


def test_form_matrix_requires_admin(client, db):
    resident = make_user(db, "formsres2@rbac.com", role="Resident")
    r = client.get("/api/v1/roles/form-matrix", headers=resident["headers"])
    assert r.status_code == 403


def test_non_admin_cannot_edit_forms(client, db):
    resident = make_user(db, "formsres3@rbac.com", role="Resident")
    role = db.query(Role).filter(Role.name == "Resident").first()
    r = client.put(
        f"/api/v1/roles/{role.id}/forms",
        json={"form_codes": ["users_roles"]},
        headers=resident["headers"],
    )
    assert r.status_code == 403


def test_a_society_admin_cannot_edit_a_shared_roles_forms(client, db):
    """A shared (standard) role's forms matrix is used by every society that has it. R11 remediation (Revision 18):
    an ordinary Society Admin editing it would silently reach every other society too, so only a platform admin may
    change it — not `require_admin` alone, which an ordinary Society Admin also satisfies."""
    admin = make_user(db, "formsadmin3b@rbac.com", role="Society Admin")
    make_user(db, "formsmgr3b@rbac.com", role="Manager")        # touch Manager so its Role row exists
    manager_role = db.query(Role).filter(Role.name == "Manager").first()
    r = client.put(
        f"/api/v1/roles/{manager_role.id}/forms",
        headers=admin["headers"],
        json={"form_codes": []},
    )
    assert r.status_code == 403


def test_my_forms_returns_default_grants_for_own_role(client, db):
    manager = make_user(db, "formsmgr1@rbac.com", role="Manager")
    r = client.get("/api/v1/roles/forms/mine", headers=manager["headers"])
    assert r.status_code == 200
    # Manager's old gap (only the two unconditional items) was deliberately
    # partially closed by granting "online_payments", "bank_reconciliation",
    # and "vendor_bills" — the FMC Manager is who records payment
    # screenshots, reconciles them against the bank statement, and pays
    # vendor bills.
    assert set(r.json()["form_codes"]) == {
        "visitors", "complaints", "notices", "online_payments", "bank_reconciliation", "vendor_bills",
        "maintenance_billing", "maintenance_elements", "staff", "checklist_templates", "accounts", "defaulters",
        "vendors", "vendor_master", "assets", "inventory", "lights_check", "manager_checklist", "amenities", "meetings", "polls", "documents", "certificates", "parcels", "domestic_help", "gym_desk", "shifting",
    }

    resident = make_user(db, "formsres4@rbac.com", role="Resident")
    place_in(db, resident, make_society(db, "Forms Matrix Society"))
    r2 = client.get("/api/v1/roles/forms/mine", headers=resident["headers"])
    assert r2.status_code == 200
    assert set(r2.json()["form_codes"]) == {"visitors", "complaints", "notices", "amenities", "edit_my_info", "my_bills", "my_shifting", "meetings", "polls", "documents", "certificates", "parcels", "domestic_help"}


def test_admin_can_grant_form_and_it_takes_effect_immediately(client, db):
    """Granting Manager the 'parking_management' form should show up in
    Manager's own /roles/forms/mine — proving the matrix edit is live. Editing a shared role's matrix is a
    platform-wide decision (R11 remediation), so the editor here is a platform admin, not a society admin."""
    admin   = make_user(db, "formsadmin3@rbac.com", role="Society Admin")
    admin["user"].is_superadmin = True
    db.commit()
    manager = make_user(db, "formsmgr2@rbac.com", role="Manager")

    pre = client.get("/api/v1/roles/forms/mine", headers=manager["headers"])
    assert "parking_management" not in pre.json()["form_codes"]

    manager_role = db.query(Role).filter(Role.name == "Manager").first()
    current_codes = {rf.form.code for rf in manager_role.role_forms}
    updated_codes = sorted(current_codes | {"parking_management"})

    put = client.put(
        f"/api/v1/roles/{manager_role.id}/forms",
        json={"form_codes": updated_codes},
        headers=admin["headers"],
    )
    assert put.status_code == 200, put.text
    assert set(put.json()["form_codes"]) == set(updated_codes)

    post = client.get("/api/v1/roles/forms/mine", headers=manager["headers"])
    assert "parking_management" in post.json()["form_codes"]


def test_admin_can_revoke_form(client, db):
    admin = make_user(db, "formsadmin4@rbac.com", role="Society Admin")
    admin["user"].is_superadmin = True
    db.commit()
    make_user(db, "formscomm1@rbac.com", role="Committee Chairman")

    committee_role = db.query(Role).filter(Role.name == "Committee Chairman").first()
    original_codes = sorted({rf.form.code for rf in committee_role.role_forms})
    assert "residents" in original_codes

    put = client.put(
        f"/api/v1/roles/{committee_role.id}/forms",
        json={"form_codes": []},
        headers=admin["headers"],
    )
    assert put.status_code == 200
    assert put.json()["form_codes"] == []

    restore = client.put(
        f"/api/v1/roles/{committee_role.id}/forms",
        json={"form_codes": original_codes},
        headers=admin["headers"],
    )
    assert restore.status_code == 200
    assert set(restore.json()["form_codes"]) == set(original_codes)


def test_update_rejects_unknown_form_code(client, db):
    admin = make_user(db, "formsadmin5@rbac.com", role="Society Admin")
    admin["user"].is_superadmin = True
    db.commit()
    make_user(db, "formsres5@rbac.com", role="Resident")
    role = db.query(Role).filter(Role.name == "Resident").first()
    r = client.put(
        f"/api/v1/roles/{role.id}/forms",
        json={"form_codes": ["not_a_real_form"]},
        headers=admin["headers"],
    )
    assert r.status_code == 422


def test_update_unknown_role_404s(client, db):
    admin = make_user(db, "formsadmin6@rbac.com", role="Society Admin")
    r = client.put(
        "/api/v1/roles/00000000-0000-0000-0000-000000000000/forms",
        json={"form_codes": []},
        headers=admin["headers"],
    )
    assert r.status_code == 404


def test_custom_role_name_gets_zero_default_forms(db):
    custom = Role(name="Totally Custom Role")
    db.add(custom); db.commit()
    db.refresh(custom)
    assert custom.role_forms == []


def test_a_society_admin_cannot_see_or_grant_the_platform_console(client, db):
    admin = make_user(db, "adm.pc@rbac.com", role="Society Admin")
    place_in(db, admin, make_society(db, "Platform Console Test Society"))
    forms = client.get("/api/v1/roles/forms", headers=admin["headers"]).json()
    assert "platform_admin" not in [f["code"] for f in forms]
    matrix = client.get("/api/v1/roles/form-matrix", headers=admin["headers"]).json()
    assert all("platform_admin" not in row["form_codes"] for row in matrix)

    # A shared role isn't theirs to touch at all (R11 remediation) — reached before any code is even validated.
    resident = db.query(Role).filter(Role.name == "Resident").first() or (make_user(db, "r.pc@rbac.com", role="Resident") and db.query(Role).filter(Role.name == "Resident").first())
    r2 = client.put(f"/api/v1/roles/{resident.id}/forms", headers=admin["headers"], json={"form_codes": ["visitors", "platform_admin"]})
    assert r2.status_code == 403

    # On their own society's custom role, "platform_admin" is still rejected as an unknown code for a non-superadmin.
    own_role = client.post("/api/v1/roles/", headers=admin["headers"], json={"name": "Custom PC Role"}).json()
    r3 = client.put(f"/api/v1/roles/{own_role['id']}/forms", headers=admin["headers"], json={"form_codes": ["visitors", "platform_admin"]})
    assert r3.status_code == 422

    # A platform admin, who can see and grant it, succeeds — including on the shared Resident role.
    platform_editor = make_user(db, "pc.editor@rbac.com", role="Society Admin")
    platform_editor["user"].is_superadmin = True
    db.commit()
    r4 = client.put(f"/api/v1/roles/{resident.id}/forms", headers=platform_editor["headers"], json={"form_codes": ["visitors", "platform_admin"]})
    assert r4.status_code == 200


def test_only_a_platform_admin_can_change_the_platform_admin_role(client, db):
    admin = make_user(db, "adm.pc2@rbac.com", role="Society Admin")
    platform = make_user(db, "pa@rbac.com", role="Platform Admin")
    role = db.query(Role).filter(Role.name == "Platform Admin").first()
    r = client.put(f"/api/v1/roles/{role.id}/forms", headers=admin["headers"], json={"form_codes": []})
    assert r.status_code == 403
