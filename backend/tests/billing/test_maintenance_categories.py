"""A society's own element categories: beside the built-in ones, without changing what already exists."""
from tests.conftest import make_user, make_society, place_in

API = "/api/v1/billing"


def _rig(db, tag):
    society = make_society(db, f"Cat Society {tag}")
    admin = place_in(db, make_user(db, f"admin@cat{tag}.com", role="Society Admin"), society)
    return society, admin["headers"]


def _category(client, h, society, name="Solar", behaves_like="water"):
    return client.post(f"{API}/categories", headers=h,
                       json={"society_id": str(society.id), "name": name, "behaves_like": behaves_like})


def _element(client, h, society, **extra):
    r = client.post(f"{API}/elements", headers=h, json={"society_id": str(society.id), "name": "Panels", **extra})
    assert r.status_code == 201, r.text
    return r.json()


def test_element_in_a_custom_category_behaves_like_its_built_in_one(client, db):
    society, admin = _rig(db, "a")
    cat = _category(client, admin, society).json()
    el = _element(client, admin, society, category_id=cat["id"], default_amount="100")
    assert (el["category"], el["category_id"], el["category_name"]) == ("water", cat["id"], "Solar")
    r = client.post(f"{API}/charges/from-elements", headers=admin,
                    json={"society_id": str(society.id), "items": [{"element_id": el["id"]}]})
    assert r.status_code == 201, r.text
    assert r.json()[0]["charge_type"] == "water"


def test_existing_elements_are_untouched_and_a_built_in_choice_clears_the_custom_one(client, db):
    society, admin = _rig(db, "b")
    before = client.get(f"{API}/elements/{society.id}", headers=admin).json()
    cat = _category(client, admin, society).json()
    after = client.get(f"{API}/elements/{society.id}", headers=admin).json()
    assert [(e["id"], e["category"], e["category_id"]) for e in before] == \
           [(e["id"], e["category"], e["category_id"]) for e in after]
    el = _element(client, admin, society, category_id=cat["id"])
    r = client.patch(f"{API}/elements/{el['id']}", headers=admin, json={"category": "parking"})
    assert (r.json()["category"], r.json()["category_id"]) == ("parking", None)


def test_names_are_unique_and_penalty_is_not_offered(client, db):
    society, admin = _rig(db, "c")
    assert _category(client, admin, society).status_code == 201
    assert _category(client, admin, society, name=" solar ").status_code == 409
    assert _category(client, admin, society, name="Sinking Fund").status_code == 409
    assert _category(client, admin, society, name="Fines", behaves_like="penalty").status_code == 422


def test_switched_off_category_stays_on_its_elements_but_takes_no_new_ones(client, db):
    society, admin = _rig(db, "d")
    cat = _category(client, admin, society).json()
    el = _element(client, admin, society, category_id=cat["id"])
    r = client.patch(f"{API}/categories/{cat['id']}", headers=admin, json={"is_active": False, "name": "Solar power"})
    assert r.status_code == 200, r.text
    assert client.get(f"{API}/categories/{society.id}", headers=admin).json() == []
    r = client.patch(f"{API}/elements/{el['id']}", headers=admin, json={"category_id": cat["id"], "name": "Panels 2"})
    assert (r.status_code, r.json()["category_name"]) == (200, "Solar power")
    r = client.post(f"{API}/elements", headers=admin,
                    json={"society_id": str(society.id), "name": "New", "category_id": cat["id"]})
    assert r.status_code == 422


def test_another_society_cannot_see_or_use_the_category(client, db):
    society, admin = _rig(db, "e")
    other, other_admin = _rig(db, "f")
    cat = _category(client, admin, society).json()
    assert client.get(f"{API}/categories/{society.id}", headers=other_admin).status_code == 403
    assert client.patch(f"{API}/categories/{cat['id']}", headers=other_admin, json={"name": "X"}).status_code == 403
    r = client.post(f"{API}/elements", headers=other_admin,
                    json={"society_id": str(other.id), "name": "N", "category_id": cat["id"]})
    assert r.status_code == 422


def test_charge_head_takes_and_changes_the_category(client, db):
    society, admin = _rig(db, "g")
    cat = _category(client, admin, society).json()
    el = _element(client, admin, society, category_id=cat["id"], default_amount="100")
    r = client.post(f"{API}/charges", headers=admin, json={"society_id": str(society.id), "element_id": el["id"]})
    assert r.status_code == 201, r.text
    head = r.json()
    assert (head["charge_type"], head["category_id"], head["category_name"]) == ("water", cat["id"], "Solar")
    url = f"{API}/charges/{head['id']}"
    r = client.patch(url, headers=admin, json={"charge_type": "amenities", "category_id": None})
    assert (r.json()["charge_type"], r.json()["category_id"]) == ("amenities", None)
    r = client.patch(url, headers=admin, json={"category_id": cat["id"]})
    assert (r.json()["charge_type"], r.json()["category_id"]) == ("water", cat["id"])
    r = client.post(f"{API}/charges", headers=admin, json={"society_id": str(society.id), "element_id": el["id"],
                                                           "charge_type": "water", "name": "Plain water"})
    assert r.json()["category_id"] is None


def test_own_category_is_its_own_line_on_the_bill_summary(client, db):
    from tests.conftest import make_wing, make_flat
    society, admin = _rig(db, "h")
    flat = make_flat(db, make_wing(db, society.id, "A").id, "101")
    cat = _category(client, admin, society, name="Festival Fund", behaves_like="amenities").json()
    el = _element(client, admin, society, category_id=cat["id"], default_amount="150")
    r = client.post(f"{API}/charges", headers=admin, json={"society_id": str(society.id), "element_id": el["id"]})
    assert r.status_code == 201, r.text
    r = client.post(f"{API}/cycles", headers=admin, json={
        "society_id": str(society.id), "name": "Jan", "cycle_start": "2026-01-01", "cycle_end": "2026-01-31",
        "due_date": "2026-02-10"})
    assert r.status_code == 201, r.text
    cycle = r.json()["id"]
    r = client.post(f"{API}/cycles/{cycle}/generate-bills", headers=admin)
    assert r.status_code in (200, 201), r.text
    bills = client.get(f"{API}/cycles/{cycle}/bills", headers=admin).json()
    bills = bills["items"] if isinstance(bills, dict) else bills
    detail = client.get(f"{API}/bills/{bills[0]['id']}", headers=admin).json()
    assert {"name": "Festival Fund", "amount": "150.00"} in detail["summary"]["heads"], detail["summary"]
    pdf = client.get(f"{API}/bills/{bills[0]['id']}/pdf", headers=admin)
    assert pdf.status_code == 200, pdf.text
