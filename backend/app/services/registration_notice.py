"""Tell the platform owner that a society has been registered.

A society can come in three ways: it registers itself (OnboardingService.self_register, which sends its own, fuller
notice), or a platform admin creates it (`POST /societies/`) or creates and initializes it in one step
(`POST /societies/register-and-initialize`). The last two use this. The notice goes to `ADMIN_NOTIFICATION_EMAIL`
(admin@duxos.in unless the deployment changes it) and, like every email here, is skipped quietly while SMTP is not set up.

It never contains a password: the temporary passwords of the default logins are shown once to whoever created the society.
"""
import logging
from datetime import datetime
from typing import Iterable, Optional

from app.core.config import settings
from app.services.email_service import EmailService

logger = logging.getLogger(__name__)


def notify_new_society(society, *, how: str, by=None, logins: Optional[Iterable[dict]] = None) -> bool:
    """Email the platform owner about `society`. `how`: a few words on how it was registered. `by`: the user who created it.
    `logins`: the default logins made for it, as dicts with `role` and `email` (any `password` in them is never used).
    Never raises: a mail problem must not undo or fail a registration."""
    to = (settings.ADMIN_NOTIFICATION_EMAIL or "").strip()
    if not to:
        return False
    try:
        place = ", ".join(p for p in (getattr(society, "city", None), getattr(society, "state", None)) if p) or "not given"
        contact = " ".join(str(p) for p in (
            getattr(society, "contact_person_name", None),
            f"<{society.contact_email}>" if getattr(society, "contact_email", None) else None,
            getattr(society, "contact_phone", None)) if p) or "not given"
        lines = [
            "A new society has been registered on AR Society ERP.",
            "",
            f"Society:       {society.name} ({getattr(society, 'society_code', None) or 'no code'})",
            f"Registered:    {how}",
            f"Registered by: {getattr(by, 'email', None) or 'not known'}",
            f"Contact:       {contact}",
            f"Location:      {place}",
            f"Wings / Flats: {getattr(society, 'total_wings', None) or '-'} / {getattr(society, 'total_flats', None) or '-'}",
            f"Plan:          {getattr(society, 'subscription_plan', None) or 'not set'}",
            f"At:            {datetime.utcnow():%d %b %Y %H:%M} UTC",
        ]
        logins = [l for l in (logins or []) if l.get("email")]
        if logins:
            lines += ["", "Default logins created (each must change its password at first sign-in; passwords are not emailed):"]
            lines += [f"  - {l.get('role', ''):<20} {l['email']}" for l in logins]
        return EmailService.send(
            to=to, subject=f"New society registered: {society.name} ({getattr(society, 'society_code', None) or 'no code'})",
            body_text="\n".join(lines))
    except Exception:                                   # a notice must never undo a registration
        logger.exception("[registration-notice] could not send the notice for society %s", getattr(society, "id", "?"))
        return False
