from datetime import date
from decimal import Decimal
from typing import Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.tenant_scope import assert_society_access
from app.models.flat import Flat
from app.models.user import User

ZERO = Decimal("0.00")


def money(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"))


def flat_for(db: Session, flat_id: UUID, user: User) -> Flat:
    flat = db.get(Flat, flat_id)
    if flat is None or not flat.is_active or not flat.wing:
        raise HTTPException(404, "Flat not found")
    assert_society_access(user, flat.wing.society_id)
    return flat


def split_amount(total: Decimal, n: int) -> list:
    """`total` in n parts to the paisa; the last takes the odd paise so the parts add up exactly."""
    each = (money(total) / n).quantize(Decimal("0.01"), rounding="ROUND_DOWN")
    parts = [each] * n
    parts[-1] = money(total) - each * (n - 1)
    return parts


def next_number(db: Session, model, society_id: UUID, prefix: str, today: date) -> str:
    fy = today.year if today.month >= 4 else today.year - 1
    label = f"{fy}-{str(fy + 1)[-2:]}"
    count = db.query(model).filter(model.society_id == society_id).count()      # includes withdrawn, so numbers never repeat
    return f"{prefix}/{label}/{count + 1:04d}"
