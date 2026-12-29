# Phase 8: Bulk bill email screens (Gmail SMTP V1)

Status: Implemented locally (not committed). Approved: "Approve and build", 2026-12-29
Depends on: Step 5 server (PR 490, merged).

## Findings
| Screen | Today |
|---|---|
| `maintenance_billing/.../billing_cycle_screen.dart` | Wing filter; next step in the header (desktop) or bottom bar (phone). No email action. |
| `maintenance_billing/.../widgets/bill_email_card.dart` | A `queued` send shows the label "Email bill" and nothing refreshes it. |

Same screen access as today (office). No route, menu, permission, API, schema or dependency change.

## Proposal

### A. Button on the billing cycle
- "Email all bills", or "Email B Wing bills" when a wing is chosen. Shown once the cycle has an issued, partly paid or
  overdue bill in that selection. Disabled, with the reason, when bill email is off.
- Desktop: in the action row under the summary (built there: in the header it overflowed by 284 px at 1024 wide in
  Marathi). Phone: in the bottom bar; the main button when there is nothing left to issue.

### B. Confirmation (from `email-preview`; nothing is sent by opening it)
```
Email B Wing bills?
  Will be emailed                 42
  Already emailed                  3
  No email or owner, skipped       4   See flats
  Failed earlier (use Retry)       1
  Over today's limit, will wait    0
Paid bills are not included. Each bill goes to the flat's primary owner.
                                   [ Cancel ]  [ Email 42 bills ]
```
Lines with zero are hidden, except the first. With nothing to send, the send button is disabled.

### C. Progress card, above the bill list
```
Bill emails · B Wing
Sent 38 of 46   [==========--]
6 waiting · 2 failed · 4 skipped
[ Retry failed (2) ]   [ See who was missed ]
```
- Follows the wing filter; hidden until something has been emailed. Refreshes every 5 seconds while mail is waiting.
- "See who was missed": a sheet of flats with the reason (failed, skipped, may not have arrived); tap opens the bill.
- After a wrong password: "Sending is paused: Gmail did not accept the password. Test the connection in Society Settings."

### D. Bill detail (fix)
A waiting send shows a disabled "Waiting to be sent" button and refreshes itself until it is sent or fails.

### Not included
A cancel button for mail already waiting (turning bill email off in Society Settings stops it: each waiting mail is
marked not sent at its turn), emailing paid bills in bulk, and choosing individual flats.

## Acceptance criteria
1. The office can email one wing or the whole cycle and sees the counts before anything is sent.
2. Progress updates without reloading, and every missed flat is listed with its reason.
3. Retry failed queues only failed sends.
4. Residents see none of this. Works at 390 and 1440 wide, both looks, English, Hindi and Marathi.
5. `flutter analyze` and `flutter test` pass, with new tests in `mobile/test/bill_email_test.dart`.

## Test results
2026-12-29, Flutter 3.47.5: `flutter test` 1390 passed, including the new bulk tests in `test/bill_email_test.dart`
(390, 1024 and 1440 wide). `flutter analyze`: no errors or warnings. `flutter build web --release` built.
Not done: running-app screenshots, Command deck check of the new card, and a check against the live server.
