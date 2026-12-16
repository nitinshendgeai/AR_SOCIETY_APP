"""The ledger ids a test chooses for a levy, an additional charge or a hand-typed charge head."""


from uuid import UUID

from app.modules.billing.models.billing import MaintenanceChargeConfig


def ledger_id(client, headers, society_id, name: str = "Other Charges Recovered") -> str:
    r = client.get(f"/api/v1/billing/credit-ledgers/{society_id}", headers=headers)
    assert r.status_code == 200, r.text
    return next(x["id"] for x in r.json() if x["name"] == name)


def classify_head(db, client, headers, society_id, head, name: str) -> None:
    """Choose the ledger of a hand-typed charge head (as an admin would in the charge head form)."""
    assert head.status_code == 201, head.text
    config = db.get(MaintenanceChargeConfig, UUID(head.json()["id"]))
    config.credit_ledger_id = UUID(ledger_id(client, headers, society_id, name))
    db.commit()
