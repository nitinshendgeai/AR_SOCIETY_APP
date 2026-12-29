# Phase 7: Bill email screens (Gmail SMTP V1)

Status: Implemented locally (not committed); screenshots pending
Scope approved: the proposal below ("Approve and build", 2026-12-28).

## Findings
The API is live (settings, send one bill, retry, send history, two resident settings); the app has no screen for any
of it, so it can only be used from the API page. Design input: `docs/implementation/GMAIL_SMTP_V1_ANALYSIS.md` 7.

| Screen (file under `mobile/lib/features/`) | Today | Who reaches it |
|---|---|---|
| `society_settings/.../society_settings_screen.dart` | Tabs General, Contact, Subscription, Security | Society Admin, committee (form `society_settings`), web |
| `maintenance_billing/.../maintenance_bill_detail_screen.dart` | View, download, share; office actions at the bottom | Office (`canManage`) and residents |
| `resident_master/.../resident_detail_screen.dart` | Sections Profile, Flat, ... | Office |
| `resident_master/.../my_home_screen.dart` | My details, Household, Vehicles | Residents, also field APK |

No route, menu, form code, permission, API, schema or dependency change is proposed.

## Proposal

### A. Society Settings: new "Bill email" tab
```
Bill email
  Gmail account
    Gmail address        [ office@gmail.com            ]
    Name residents see   [ Green Park CHS              ]
    Reply-to (optional)  [                             ]
    App Password         [ Saved - type to replace     ]  show/hide
    How to create an App Password  (opens 4 short steps)
    Send bills from this account   [ on / off ]
  Connection
    Last test: Passed, 28 Dec 2026 3:04 PM          [ Test connection ]
  [ Remove account ]                                        [ Save ]
```
- Uses `SettingsColumn`, `FormSection`, `FormSwitchTile`, `AppStateViews`. The password is never prefilled.
- Committee: read-only, with "Only the Society Admin can change this". Remove asks for confirmation.
- The test result names the step that failed, and says the test mail goes to your own login email.

### B. Bill detail: "Email" card, office only, below View / Download / Share
```
Email
  Not emailed yet                                     [ Email bill ]
  Sent to R. Patil (patil@example.com), 28 Dec 3:10 PM   [ Send again ]
  Failed: Gmail did not accept the password           [ Retry ]
  Not sent: no primary owner recorded for this flat   [ Email bill ]
  May not have arrived (connection lost)              [ Send again ]
```
- Shown for issued, partly paid, overdue and paid bills. If email is off: the button is disabled with the reason.
- "Email bill" confirms first. "Send again" needs a reason and a confirmation; for "may not have arrived" it warns
  that the owner could receive it twice.
- State comes from the cycle's send history, filtered to this bill. The recipient is shown after sending, because
  there is no preview call for one bill.
- Phone: full-width button, 48 px. Desktop: button at the right of the card.

### C. Resident detail (office): "Bill email" section
- Switch **Authorised billing recipient** for owners and co-owners. Society Admin and committee only.
- Switch **Do not email bills**, editable only when the resident has no app login, asking for a reason.
- Both save at once. A refusal from the server is shown as given.
- This differs from analysis 7, which put them on the resident form: they have their own calls and audit, so saving
  them apart from the form avoids a half-saved form.

### D. My Home (resident): "Bill emails"
- Switch **Do not email my bills**, saves at once (not an approval request, unlike Edit My Info).
- Billing recipient shown read-only, only when on. One setting per flat.

### Not in this proposal
"Email all bills" on the billing cycle screen, progress and daily limit: they need Step 5 (queue and bulk send).

## Text (English / Hindi / Marathi; Hindi and Marathi need native review)
| English | Hindi | Marathi |
|---|---|---|
| Bill email | बिल ईमेल | बिल ईमेल |
| Email bill | बिल ईमेल करें | बिल ईमेल करा |
| Send again | फिर भेजें | पुन्हा पाठवा |
| Test connection | कनेक्शन जाँचें | कनेक्शन तपासा |
| Do not email my bills | मेरे बिल ईमेल न करें | माझी बिले ईमेल करू नका |
| Authorised billing recipient | अधिकृत बिल प्राप्तकर्ता | अधिकृत बिल प्राप्तकर्ता |

Server refusal messages are in English; status and skip reasons are translated in the app from their codes.

## Acceptance criteria
1. A Society Admin can save, test, turn on and remove the account without the API page; the password is never shown.
2. A committee member sees the tab read-only; a Manager sees no new settings access.
3. An office user can email, retry and send again one bill and sees who got it or why not; a resident sees no Email card.
4. A resident can stop and restart bill emails from My Home, on phone and in the field APK.
5. Each surface has loading, error and success states, works at 390 and 1440 wide, in both looks and in Marathi.
6. `flutter analyze` and `flutter test` pass, with new tests in `mobile/test/bill_email_test.dart`.

## Implementation notes (after approval)
- New: `maintenance_billing/data/bill_email_api.dart`, `.../widgets/bill_email_card.dart`,
  `society_settings/presentation/bill_email_tab.dart`, `resident_master/.../widgets/bill_email_section.dart`.
- Edited: the four screens, the resident model (three fields), `translations.dart`.
- The office opt-out switch is offered only when no login is linked; the server also allows it for a disabled login.
- The Remove button is offered to the Society Admin only, as the server allows.

## Change after live test (2026-12-29)
Requested by the project owner: the email button (Email bill / Retry / Send again) sits in the row with View,
Download and Share; the Email card below now only reports status.

## Test results
2026-12-28, Flutter 3.47.5: `flutter test` 1376 passed; `test/bill_email_test.dart` 18 of them (actions, roles,
Marathi at 390 and 1440 in both looks). `flutter analyze`: no errors or warnings. `flutter build web --release` built.
Not done: running-app screenshots, and a check against the live server.

## Follow-ups (out of scope)
- Step 5 screens on the billing cycle. Screenshots need a demo backend (DD-005).
