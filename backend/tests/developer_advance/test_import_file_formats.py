"""Uploading the sheet: the wing may be written "Wing A" or "A", dates in the usual Indian formats are read, and a sheet
whose headings are wrong says which ones, instead of failing every row."""
import io

from tests.developer_advance.helpers import API, Rig

HEAD = "Wing,Flat Number,Resident Name,Original Advance Amount,Payment Date,Payment Reference,Advance Start Period,Advance End Period\n"


def _upload(rig, text, name="sheet.csv", dry=True):
    return rig.client.post(f"{API}/society/{rig.sid}/import-file", params={"dry_run": str(dry).lower()},
                           files={"file": (name, io.BytesIO(text.encode()), "text/csv")}, headers=rig.mh)


def _rig_with_plain_wing_names(client, db, tag):
    rig = Rig(client, db, tag)
    for w in rig.wings.values():          # the society calls its wings "A" and "B", not "Wing A"
        w.name, w.code = w.code, None
    db.commit()
    return rig


def test_wing_a_in_the_sheet_finds_a_wing_named_a(client, db):
    rig = _rig_with_plain_wing_names(client, db, "fmt1")
    for wing in ("Wing A", "A", "wing a", "Block A", "WING-A"):
        r = _upload(rig, HEAD + f"{wing},101,,30000,2026-03-10,UTR1,2026-04,2026-09\n")
        assert r.status_code == 200, (wing, r.text)
        assert r.json()["summary"]["errors"] == 0, (wing, r.json())
    r = _upload(rig, HEAD + "Wing Z,101,,30000,2026-03-10,UTR1,2026-04,2026-09\n")
    assert "No flat 101 in wing Wing Z" in str(r.json())


def test_common_date_and_month_formats_are_read(client, db):
    rig = Rig(client, db, "fmt2")
    rows = ["Wing A,101,,30000,10-Mar-2026,U1,Apr-2026,Sep-2026", "Wing A,102,,30000,10/03/2026,U2,04/2026,09/2026",
            "Wing A,103,,30000,10 Mar 2026,U3,Apr 2026,Sep 2026", "Wing B,101,,30000,10/03/26,U4,2026-04,2026-09",
            "Wing B,102,,30000,10.03.2026,U5,Apr-26,Sep-26"]
    r = _upload(rig, HEAD + "\n".join(rows) + "\n")
    assert r.status_code == 200 and r.json()["summary"]["errors"] == 0, r.text


def test_a_blank_amount_or_date_is_called_required_and_a_bad_date_shows_the_formats(client, db):
    rig = Rig(client, db, "fmt3")
    r = _upload(rig, HEAD + "Wing A,101,,,,U1,2026-04,2026-09\nWing A,102,,100,31-31-2026,U2,2026-04,2026-09\n")
    text = str(r.json())
    assert "Amount is required" in text and "Date is required" in text
    assert "15-Jul-2026" in text and "day/month/year" in text


def test_a_sheet_with_unrecognised_headings_names_them(client, db):
    rig = Rig(client, db, "fmt4")
    r = _upload(rig, "Block,Flat,Rs,Date paid\nWing A,101,30000,2026-03-10\n")
    assert r.status_code == 422
    msg = r.json()["detail"]
    assert "Original Advance Amount" not in msg or "Not found" in msg
    assert "Advance Start Period" in msg and "Rs" in msg and "Download the template" in msg


def test_resident_names_are_matched_ignoring_titles_spacing_and_several_owners(client, db):
    from app.models.resident import Resident
    rig = Rig(client, db, "fmt5")
    f = rig.flats["A-101"]
    db.add(Resident(full_name="Ajitkumar Shyamlal Kori", flat_id=f.id, is_primary=False))
    db.add(Resident(full_name="Lalitha Ajitkumar Kori", flat_id=f.id, is_primary=False))
    db.commit()
    names = {"A-101": "Mr. Ajitkumar Shyamlal Kori & Lalitha Ajitkumar Kori", "A-102": "Mr.Owner  A102",
             "A-103": "MRS. OWNER A103", "B-101": "Owner B101"}
    rows = "".join(f"Wing {k[0]},{k[2:]},{v},30000,2026-03-10,U{n},2026-04,2026-09\n" for n, (k, v) in enumerate(names.items()))
    r = _upload(rig, HEAD + rows)
    assert r.status_code == 200 and r.json()["summary"]["errors"] == 0, r.text
    bad = _upload(rig, HEAD + "Wing A,102,Mr. Someone Else,30000,2026-03-10,U9,2026-04,2026-09\n")
    msg = str(bad.json())
    assert "no resident named 'Mr. Someone Else'" in msg and "on record: Owner A102" in msg
