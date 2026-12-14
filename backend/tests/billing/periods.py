"""Dates for a test's next billing cycle: each cycle covers its own days, as a society's monthly bills do. A charge
already billed to a flat for some days is refused for them again."""
from datetime import date, timedelta


def next_period(client, headers, society_id, days: int = 30):
    cycles = client.get(f"/api/v1/billing/cycles/{society_id}", headers=headers).json()
    start = max([date.fromisoformat(c["cycle_end"]) + timedelta(days=1) for c in cycles], default=date.today())
    return start, start + timedelta(days=days)
