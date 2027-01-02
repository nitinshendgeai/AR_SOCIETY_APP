# Push notifications (Firebase Cloud Messaging)

Alerts that need someone *now* — a visitor at the gate for a resident, the
resident's approve/reject for the guard — are pushed to the user's phone and
browser, so they arrive even when the app is closed. Everything else stays an
in-app notification.

Firebase project: **`society-app-186ff`** (project number 666567205264).
Its settings — API key, web and Android app ids, sender id, Web Push key —
are built into the app (`mobile/lib/core/push/push_config.dart` and
`mobile/web/firebase-config.js`); they aren't secret. The one secret, the
service-account key the backend sends with, is set only on Railway.

| Where | Status |
|---|---|
| Web app (society.duxos.in) | built in |
| Backend | needs `FIREBASE_SERVICE_ACCOUNT_JSON` on Railway |
| Android app (`in.duxos.society`) | built in |

Until the backend has the service-account key, nothing is pushed and the app
behaves as before (residents still see waiting visitors on their dashboard,
refreshed every 15 seconds).

## How it works

1. After sign-in the app asks for notification permission, gets the device's
   FCM token and registers it: `POST /api/v1/notifications/devices`
   (`device_tokens` table; one user can have several devices).
2. `NotificationService.send(..., push=True, action_url="/visitors/pending")`
   stores the in-app notification and hands it to `PushService`, which sends
   it through the FCM HTTP v1 API on a background thread.
3. Tapping the notification opens the app on `action_url`
   (web: `WEB_APP_URL/#/visitors/pending`).
4. Tokens FCM reports as unregistered (app uninstalled, browser data cleared)
   are switched off. Signing out unregisters the device.

## The visitor alert

A visitor at the gate is an **urgent** push (`NotificationService.send(..., urgent=True)`), which the app answers
differently from the ordinary chime:

- **Who is alerted:** every app login of the flat's household (all current tenants of a rented flat, otherwise all
  residents of the flat), on every phone or browser each has registered, plus anyone the guard named. All of them see
  the visitor as waiting, and the first to approve or reject decides. The owner of a rented flat is not alerted.
- **App closed or in the background (Android):** the push goes to the `visitor_alerts_v3` notification channel at top
  priority (a heads-up notification) with the app's own **loud ring** (`res/raw/visitor_loud.wav`, about 20 seconds),
  played as an incoming ring at the phone's **ring volume**, with a long vibration, and shown on the lock screen. The
  channel is created in `MainActivity.kt` when the app starts; Android takes sound and importance from the channel, so
  the id (`RING_CHANNEL_ID` in `push_service.py`) must match, and changing the sound later needs a new id. The user's
  own channel settings win (Settings → Apps → DuxOS → Notifications → Visitor at the gate). A phone on silent or Do
  Not Disturb stays quiet.
- **Older installs** register as `android` and are still sent to `visitor_alerts_v2` (the phone's default notification
  tone). An app with the loud ring registers as `android-ring`. Residents get the loud ring only after updating.
- **App open:** Android shows nothing for a push in the foreground, so the app plays the same ring itself and puts a
  blocking alert on screen with **Review** (opens the approvals) and **Later**; either one stops the ring.
- **Web app (browser):** a browser cannot ring for a push notification, so the open page rings itself
  (`web/visitor_ring.wav`, played by `web_ring_web.dart`), with the same alert. This works while the tab is open,
  visible or in the background (the service worker, `web/firebase-messaging-sw.js`, tells the page when the tab is
  hidden). Two limits come from the browser: the person must have **tapped or pressed a key on the page once since it
  loaded** (browsers refuse sound otherwise), and a browser that is **closed** has no page to ring: it shows the
  notification, which stays on screen until answered and vibrates where the device does, with whatever sound the
  computer or phone gives a notification. For a ring that works with everything closed, use the Android app.
- It is not a full-screen incoming-call screen over a locked phone; that needs more Android permissions and is a
  separate piece of work.

Other pushes (the guard hearing a decision) keep the ordinary default sound.

## Setup

### 1. Backend (Railway service `AR_SOCIETY_APP`) — required
1. Firebase console → project `society-app-186ff` → **Project settings →
   Service accounts → Generate new private key**. This downloads a JSON file;
   keep it secret (it lets anyone send pushes as the app) and never commit it.
2. Railway → `AR_SOCIETY_APP` → **Variables** → add
   `FIREBASE_SERVICE_ACCOUNT_JSON` with the whole file contents as its value.
3. Optional: `WEB_APP_URL` (default `https://society.duxos.in`) — where a
   clicked web notification opens.

### 2. Android app
Nothing to set: the Firebase Android app for package `in.duxos.society`
(App ID `1:666567205264:android:cc830ab7d3e6af7a129315`) is built into
`push_config.dart`, and no `google-services.json` or Google services Gradle
plugin is needed. If the app's `applicationId` ever changes, register a new
Firebase Android app with the new package and update `androidAppId`.

### Pointing a build at another Firebase project
Override the built-in values with `--dart-define=FIREBASE_API_KEY=…`,
`FIREBASE_PROJECT_ID`, `FIREBASE_MESSAGING_SENDER_ID`, `FIREBASE_WEB_APP_ID`,
`FIREBASE_VAPID_KEY`, `FIREBASE_ANDROID_APP_ID` — for the web Docker build, as variables on the Railway
web service (the Dockerfile then also rewrites `firebase-config.js`).

## Checking it works
The quickest check is **Society Settings → Security → Push notifications**: it says whether the server has the Firebase
key (on or off), how many phones and browsers are registered, and **Send a test to my devices** pushes a test to your
own devices (`GET /notifications/push-status`, `POST /notifications/push-test`; admin or committee only, nothing
secret is returned).

1. Sign in on the web app as a resident and click **Allow** when the browser
   asks about notifications.
2. As the guard, log a visitor for that resident's flat.
3. The resident gets "Visitor at Gate — … is at the gate for Wing A-102",
   even with the tab closed; clicking it opens Pending Approvals.

If nothing arrives: check the backend logs for `[push]` lines, and in the
browser that notifications are allowed for the site.

## Limits
- **iPhone/iPad (Safari):** web push only works after the resident adds the
  site to the Home Screen (Share → Add to Home Screen) and opens it from
  there. There's no native iOS app yet.
- Browsers or networks that block `gstatic.com` / `googleapis.com` (some ad
  blockers, office firewalls) get no push; the app still works and polls.
