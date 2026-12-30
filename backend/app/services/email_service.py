"""
EmailService — sends transactional email over SMTP.

Configuration: SMTP_HOST (and SMTP_PORT/USERNAME/PASSWORD/FROM_EMAIL/
USE_TLS) in settings. While SMTP_HOST is empty, email is off and every
call is a no-op, so the rest of the app works the same without a mail
provider configured.

With SMTP_USE_TLS on, STARTTLS verifies the server's certificate chain and that
it was issued for SMTP_HOST, using the system's trusted authorities. If that
fails, or the server offers no STARTTLS, nothing is sent: there is no login and
no unverified or unencrypted retry.

A login is only ever sent over that verified connection: with SMTP_USERNAME set
and SMTP_USE_TLS off, nothing is sent at all. Sending without a username works
with TLS on or off.

Once the server has accepted the message, a failure while closing the
connection (QUIT) is only a warning and the send still counts as delivered.

Log lines carry no credential, recipient, subject or server reply text.

Delivery runs on a background thread so a slow or failing SMTP call never
holds up the request that triggered it (e.g. a society self-registering).
"""
import logging
import smtplib
import ssl
import threading
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from app.core.config import settings

from typing import Optional

logger = logging.getLogger(__name__)


class AccountDeliveryError(Exception):
    """A send through a given account failed. `stage` is connect, tls, login or send; `detail` is safe to log.
    At the send stage, `refused` means the server said no; otherwise it may have taken the message. `code` is the
    server's SMTP reply code when it gave one; `quota` means the account's daily sending limit is used up."""

    def __init__(self, stage: str, detail: str, refused: bool = False, code: Optional[int] = None,
                 quota: bool = False):
        super().__init__(f"{stage}: {detail}")
        self.stage, self.detail, self.refused, self.code, self.quota = stage, detail, refused, code, quota


_REFUSALS = (smtplib.SMTPSenderRefused, smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError)


class EmailService:
    # Tests set this to False to deliver inline.
    run_in_background = True

    @classmethod
    def enabled(cls) -> bool:
        return bool(settings.SMTP_HOST.strip())

    @classmethod
    def send(cls, to: str, subject: str, body_text: str) -> bool:
        """Send a plain-text email to `to`. Never raises."""
        if not cls.enabled():
            logger.info("[email] SMTP not configured, skipping email")
            return False

        message = MIMEMultipart()
        message["From"] = settings.SMTP_FROM_EMAIL or settings.SMTP_USERNAME
        message["To"] = to
        message["Subject"] = subject
        message.attach(MIMEText(body_text, "plain"))

        if cls.run_in_background:
            threading.Thread(target=cls._deliver, args=(to, message), daemon=True).start()
            return True
        return cls._deliver(to, message)

    @classmethod
    def _deliver(cls, to: str, message: MIMEMultipart) -> bool:
        if settings.SMTP_USERNAME:
            if not settings.SMTP_USE_TLS:
                logger.error("[email] delivery refused: SMTP login requires SMTP_USE_TLS=true")
                return False
            # smtplib can only encode ASCII, and its encoding error quotes the character and its position.
            if not (settings.SMTP_USERNAME.isascii() and settings.SMTP_PASSWORD.isascii()):
                logger.error("[email] delivery refused: SMTP username and password must be ASCII")
                return False
        accepted = False
        try:
            with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as server:
                if settings.SMTP_USE_TLS:
                    # Without a context smtplib encrypts but accepts any certificate.
                    server.starttls(context=ssl.create_default_context())
                if settings.SMTP_USERNAME:
                    server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
                server.sendmail(message["From"], [to], message.as_string())
                accepted = True
            return True
        except Exception as e:
            if accepted:        # only the goodbye failed; calling this a failure would invite a duplicate send
                logger.warning(f"[email] message accepted by the server, but closing the connection failed: {cls._describe(e)}")
                return True
            logger.error(f"[email] delivery failed: {cls._describe(e)}")
            return False

    @classmethod
    def deliver_with_account(cls, message: MIMEMultipart, *, host: str, port: int,
                             username: str, password: str) -> None:
        """Send `message` through a given account, now, in the caller's thread. STARTTLS with a verified certificate
        is always used, whatever the platform's own SMTP settings say. Raises AccountDeliveryError."""
        stage, accepted, failure, refused, code, quota = "connect", False, None, False, None, False
        try:
            with smtplib.SMTP(host, port, timeout=10) as server:
                stage = "tls"
                server.starttls(context=ssl.create_default_context())
                stage = "login"
                server.login(username, password)
                stage = "send"
                server.sendmail(username, [message["To"]], message.as_string())
                accepted = True
        except Exception as e:
            if accepted:
                logger.warning(f"[email] message accepted by the server, but closing the connection failed: {cls._describe(e)}")
            else:
                failure, refused = cls._describe(e), isinstance(e, _REFUSALS)
                code, quota = cls._reply(e)
        if failure:     # raised outside the except block, so the original exception is not attached to it
            logger.error(f"[email] account delivery failed at {stage}: {failure}")
            raise AccountDeliveryError(stage, failure, refused, code, quota)

    @staticmethod
    def _reply(error: Exception) -> tuple:
        """The server's reply code, and whether it says the daily sending limit is used up (Gmail: 5.4.5)."""
        if isinstance(error, smtplib.SMTPRecipientsRefused):
            replies = list(error.recipients.values())
        elif isinstance(error, smtplib.SMTPResponseException):
            replies = [(error.smtp_code, error.smtp_error)]
        else:
            return None, False
        if not replies:
            return None, False
        code, text = replies[0]
        return code, b"5.4.5" in (text if isinstance(text, bytes) else str(text).encode())

    @staticmethod
    def _describe(error: Exception) -> str:
        """What can safely be logged about a failure. The exception's own text is left out: it can quote the
        server's reply, the recipient or the value being encoded."""
        detail = type(error).__name__
        if isinstance(error, smtplib.SMTPResponseException):
            detail += f" (SMTP {error.smtp_code})"
        elif isinstance(error, ssl.SSLCertVerificationError):
            detail += f" (CERTIFICATE_VERIFY_FAILED: {error.verify_message})"
        return detail
