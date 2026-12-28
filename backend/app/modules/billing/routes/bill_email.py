"""Society Gmail settings for bill email.

Who may do what is checked here by role and platform-admin flag, not by the editable `admin` permissions:
view: manager and above of the society; save and test: its Society Admin or a platform admin;
remove: its Society Admin only.
"""
from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, SecretStr, field_validator
from sqlalchemy.orm import Session

from app.core.dependencies import _user_has_permission, get_current_user
from app.db.session import get_db
from app.models.society import Society
from app.models.user import User
from app.modules.billing.services import bill_email as service
from app.schemas import validators as val
from app.schemas.common import OrmBase

router = APIRouter(prefix="/billing", tags=["Bill Email"])


class EmailSettingsSave(OrmBase):
    gmail_address: str
    sender_name: str = Field(max_length=120)
    reply_to: Optional[str] = None
    app_password: Optional[SecretStr] = None          # write-only; left out keeps the stored one
    is_enabled: Optional[bool] = None
    daily_limit: Optional[int] = Field(default=None, ge=1, le=2000)

    _reply_to = field_validator("reply_to", mode="before")(val.email)

    @field_validator("gmail_address", mode="before")
    @classmethod
    def _address(cls, v):
        v = val.email(v)
        if v is None or not v.isascii():
            raise ValueError("Enter the Gmail or Google Workspace address")
        return v

    @field_validator("sender_name", mode="before")
    @classmethod
    def _sender(cls, v):
        v = val.text(v)                               # collapses line breaks, so none reaches a mail header
        if v is None or not v.isprintable():
            raise ValueError("Enter the name residents will see as the sender")
        return v

    @field_validator("app_password")
    @classmethod
    def _password(cls, v):
        if v is None:
            return None
        value = "".join(v.get_secret_value().split())     # Google shows it in groups of four
        if not value:
            return None
        if len(value) != 16 or not (value.isascii() and value.isalnum()):
            raise ValueError("An App Password is the 16-character code Google creates, not your normal password")
        return SecretStr(value)


class EmailSettingsOut(OrmBase):
    configured: bool
    gmail_address: Optional[str] = None
    sender_name: Optional[str] = None
    reply_to: Optional[str] = None
    is_enabled: bool = False
    daily_limit: int = 400
    has_password: bool = False
    last_test_at: Optional[datetime] = None
    last_test_ok: Optional[bool] = None
    last_test_error: Optional[str] = None


class EmailTestOut(OrmBase):
    ok: bool
    stage: Optional[str] = None           # where it failed: connect, tls, login or send
    message: str
    tested_at: datetime


def _is_society_admin(user: User, society_id: UUID) -> bool:
    return user.society_id == society_id and any(ur.role and ur.role.name == "Society Admin" for ur in user.user_roles)


def _require(allowed: bool, db: Session, society_id: UUID, detail: str) -> None:
    if not allowed:
        raise HTTPException(403, detail)
    if db.get(Society, society_id) is None:
        raise HTTPException(404, "Society not found")


def _out(row) -> EmailSettingsOut:
    if row is None:
        return EmailSettingsOut(configured=False)
    return EmailSettingsOut(configured=True, has_password=bool(row.app_password_encrypted), **{
        f: getattr(row, f) for f in ("gmail_address", "sender_name", "reply_to", "is_enabled", "daily_limit",
                                     "last_test_at", "last_test_ok", "last_test_error")})


@router.get("/email-settings/{society_id}", response_model=EmailSettingsOut)
def read_email_settings(society_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _require(user.is_superadmin or (user.society_id == society_id and _user_has_permission(user, "manager_above")),
             db, society_id, "Only the society's office can view its mail settings")
    return _out(service.get_settings(db, society_id))


@router.put("/email-settings/{society_id}", response_model=EmailSettingsOut)
def save_email_settings(society_id: UUID, data: EmailSettingsSave, request: Request,
                        db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _require(user.is_superadmin or _is_society_admin(user, society_id), db, society_id,
             "Only the Society Admin can change the mail account")
    password = data.app_password.get_secret_value() if data.app_password else None
    return _out(service.save_settings(
        db, user, request, society_id, gmail_address=data.gmail_address, sender_name=data.sender_name,
        reply_to=data.reply_to, app_password=password, is_enabled=data.is_enabled, daily_limit=data.daily_limit))


@router.delete("/email-settings/{society_id}", status_code=204)
def remove_email_settings(society_id: UUID, request: Request,
                          db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _require(not user.is_superadmin and _is_society_admin(user, society_id), db, society_id,
             "Only the Society Admin can remove the mail account")
    service.remove_settings(db, user, request, society_id)


@router.post("/email-settings/{society_id}/test", response_model=EmailTestOut)
def test_email_settings(society_id: UUID, request: Request,
                        db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _require(user.is_superadmin or _is_society_admin(user, society_id), db, society_id,
             "Only the Society Admin can test the mail account")
    return service.test_connection(db, user, request, society_id)
