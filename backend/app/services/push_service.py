"""
PushService — delivers notifications to users' phones and browsers through
Firebase Cloud Messaging (HTTP v1 API).

Configuration: FIREBASE_SERVICE_ACCOUNT_JSON holds the Firebase project's
service-account key (Project settings → Service accounts → Generate new
private key), pasted whole. While it's empty, push is off and every call is
a no-op, so the rest of the app works the same without Firebase.

Delivery runs on a background thread so a slow or failing FCM call never
holds up the request that triggered it (a guard logging a visitor). Tokens
FCM reports as no longer registered are switched off.
"""
import json
import logging
import threading
import time
from datetime import datetime
from typing import Dict, List, Optional
from uuid import UUID

import httpx
from jose import jwt
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.device_token import DeviceToken
from app.models.user_session import UserSession

logger = logging.getLogger(__name__)

FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
# FCM answers these for a token that will never work again.
DEAD_TOKEN_ERRORS = {"UNREGISTERED", "NOT_FOUND"}
# The Android notification channels an urgent push (a visitor at the gate) goes to. The app creates its channel at
# start-up (MainActivity.kt); Android reads sound and importance from the channel, not from the message, and keeps a
# channel's settings once created, so a new sound means a new id. Each app version has only its own channel and says
# which by the platform it registers with; naming a channel it lacks would ring it on Android's quiet fallback.
# A test keeps RINGTONE_CHANNEL_ID and the one in MainActivity.kt the same.
URGENT_CHANNEL_ID = "visitor_alerts_v2"        # "android": the phone's notification tone
RING_CHANNEL_ID = "visitor_alerts_v3"          # "android-ring": the app's own bundled ring (build 7)
RINGTONE_CHANNEL_ID = "visitor_alerts_v4"      # "android-ringtone": the phone's ringtone
CHANNEL_BY_PLATFORM = {"android-ring": RING_CHANNEL_ID, "android-ringtone": RINGTONE_CHANNEL_ID}


class PushService:
    # Tests set this to False to deliver inline.
    run_in_background = True

    _account: Optional[dict] = None
    _account_source: Optional[str] = None
    _access_token: Optional[str] = None
    _access_token_expires: float = 0
    _lock = threading.Lock()

    # ── Configuration ─────────────────────────────────────────────────────────

    @classmethod
    def _service_account(cls) -> Optional[dict]:
        raw = settings.FIREBASE_SERVICE_ACCOUNT_JSON.strip()
        if not raw:
            return None
        if cls._account_source != raw:
            try:
                account = json.loads(raw)
                assert account["project_id"] and account["client_email"] and account["private_key"]
            except Exception:
                logger.error("[push] FIREBASE_SERVICE_ACCOUNT_JSON is not a valid service-account key")
                return None
            cls._account, cls._account_source = account, raw
            cls._access_token, cls._access_token_expires = None, 0
        return cls._account

    @classmethod
    def enabled(cls) -> bool:
        return cls._service_account() is not None

    # ── Sending ───────────────────────────────────────────────────────────────

    @classmethod
    def send_to_user(cls, db: Session, user_id: UUID, title: str, body: str,
                     route: Optional[str] = None, data: Optional[Dict[str, str]] = None,
                     urgent: bool = False) -> int:
        """Push to every active device of `user_id`. `route` is the app
        screen a tap opens (e.g. "/visitors/pending"). `urgent` is for
        someone waiting right now (a visitor at the gate): on Android it uses
        the visitor channel (the phone's ringtone) at top priority, and the app, if open, shows
        an alert and plays the same ring instead of waiting for the user to notice.
        Returns how many devices it was sent to. Never raises."""
        try:
            if not cls.enabled():
                return 0
            signed_out = db.query(UserSession.id).filter(UserSession.revoked_at.isnot(None))
            devices = db.query(DeviceToken.token, DeviceToken.platform).filter(
                DeviceToken.user_id == user_id, DeviceToken.is_active == True,
                or_(DeviceToken.session_id.is_(None), DeviceToken.session_id.notin_(signed_out))).all()
            if not devices:
                return 0
            payload = {k: str(v) for k, v in (data or {}).items() if v is not None}
            if route:
                payload["route"] = route
            if urgent:
                payload["urgent"] = "1"
            messages = [cls._message(t, title, body, route, payload, urgent,
                                     CHANNEL_BY_PLATFORM.get(platform, URGENT_CHANNEL_ID))
                        for t, platform in devices]
            if cls.run_in_background:
                threading.Thread(target=cls._deliver, args=(messages,), daemon=True).start()
            else:
                cls._deliver(messages, db)
            return len(messages)
        except Exception as e:
            logger.error(f"[push] send_to_user failed: {e}")
            return 0

    @staticmethod
    def _message(token: str, title: str, body: str, route: Optional[str], data: Dict[str, str],
                 urgent: bool = False, channel_id: str = URGENT_CHANNEL_ID) -> dict:
        android_notification = {"sound": "default"}
        if urgent:
            # `sound` is for phones older than Android 8, which have no channels: the standard tone.
            android_notification = {"channel_id": channel_id, "notification_priority": "PRIORITY_MAX",
                                    "visibility": "PUBLIC", "default_vibrate_timings": True, "sound": "default"}
        message = {
            "token": token,
            "notification": {"title": title, "body": body},
            "data": data,
            "android": {"priority": "high", "notification": android_notification},
        }
        if route:
            # Web: the notification opens the app on that screen.
            message["webpush"] = {"fcm_options": {"link": f"{settings.WEB_APP_URL.rstrip('/')}/#{route}"}}
        if urgent:
            # A browser cannot ring for a push; the best it can do is stay on screen until answered, buzz, and be
            # delivered at once. (An open tab rings through the page: web/firebase-messaging-sw.js, web_ring_web.dart.)
            webpush = message.setdefault("webpush", {})
            webpush["headers"] = {"Urgency": "high"}
            webpush["notification"] = {"requireInteraction": True, "tag": "visitor-at-gate", "renotify": True,
                                       "silent": False, "vibrate": [500, 250, 500, 250, 500]}
        return message

    @classmethod
    def _deliver(cls, messages: List[dict], db: Optional[Session] = None) -> None:
        account = cls._service_account()
        if not account:
            return
        url = f"https://fcm.googleapis.com/v1/projects/{account['project_id']}/messages:send"
        dead: List[str] = []
        try:
            headers = {"Authorization": f"Bearer {cls._token(account)}"}
            with httpx.Client(timeout=10) as client:
                for message in messages:
                    r = cls._post(client, url, headers, {"message": message})
                    if r.status_code == 200:
                        continue
                    if cls._error_code(r) in DEAD_TOKEN_ERRORS:
                        dead.append(message["token"])
                    else:
                        logger.warning(f"[push] FCM {r.status_code}: {r.text[:300]}")
        except Exception as e:
            logger.error(f"[push] delivery failed: {e}")
        if dead:
            cls._deactivate(dead, db)

    @staticmethod
    def _post(client: httpx.Client, url: str, headers: dict, body: dict) -> httpx.Response:
        return client.post(url, headers=headers, json=body)

    @staticmethod
    def _error_code(r: httpx.Response) -> Optional[str]:
        try:
            for detail in r.json()["error"].get("details", []):
                if detail.get("errorCode"):
                    return detail["errorCode"]
            return r.json()["error"].get("status")
        except Exception:
            return None

    @classmethod
    def _token(cls, account: dict) -> str:
        """OAuth access token for FCM, from a JWT signed with the service
        account's key (the service-account flow Google's client libraries
        use), cached until shortly before it expires."""
        with cls._lock:
            if cls._access_token and time.time() < cls._access_token_expires - 60:
                return cls._access_token
            now = int(time.time())
            token_uri = account.get("token_uri", "https://oauth2.googleapis.com/token")
            assertion = jwt.encode(
                {"iss": account["client_email"], "scope": FCM_SCOPE, "aud": token_uri,
                 "iat": now, "exp": now + 3600},
                account["private_key"], algorithm="RS256",
            )
            r = httpx.post(token_uri, timeout=10, data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": assertion,
            })
            r.raise_for_status()
            body = r.json()
            cls._access_token = body["access_token"]
            cls._access_token_expires = now + int(body.get("expires_in", 3600))
            return cls._access_token

    @staticmethod
    def _deactivate(tokens: List[str], db: Optional[Session] = None) -> None:
        """Switch the tokens off — in `db` when delivering inline, otherwise
        (background thread) in a session of its own."""
        own = db is None
        if own:
            from app.db.session import get_session_factory
            db = get_session_factory()()
        try:
            db.query(DeviceToken).filter(DeviceToken.token.in_(tokens)).update(
                {DeviceToken.is_active: False, DeviceToken.updated_at: datetime.utcnow()},
                synchronize_session=False)
            db.commit()
            logger.info(f"[push] switched off {len(tokens)} unregistered device token(s)")
        except Exception as e:
            logger.error(f"[push] could not switch off tokens: {e}")
        finally:
            if own:
                db.close()

    # ── Devices ───────────────────────────────────────────────────────────────

    @staticmethod
    def register_device(db: Session, user_id: UUID, token: str, platform: str,
                        session_id: Optional[UUID] = None) -> DeviceToken:
        """Remember `token` for `user_id`. A token already known (the same
        browser/phone) moves to this user — whoever signed in on it last."""
        now = datetime.utcnow()
        device = db.query(DeviceToken).filter(DeviceToken.token == token).first()
        if device:
            device.user_id, device.platform, device.is_active, device.last_seen_at = user_id, platform, True, now
            device.session_id = session_id
        else:
            device = DeviceToken(user_id=user_id, token=token, platform=platform, last_seen_at=now,
                                 session_id=session_id)
            db.add(device)
        db.commit()
        db.refresh(device)
        return device

    @staticmethod
    def unregister_device(db: Session, user_id: UUID, token: str) -> bool:
        device = db.query(DeviceToken).filter(
            DeviceToken.token == token, DeviceToken.user_id == user_id).first()
        if not device:
            return False
        device.is_active = False
        db.commit()
        return True
