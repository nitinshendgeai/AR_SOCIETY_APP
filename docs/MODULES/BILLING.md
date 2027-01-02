# Billing Module

## Purpose
Maintenance billing lifecycle: charge config → billing cycle → per-flat invoices → payments → due tracking.

## Core Entities
| Entity | Table | Purpose |
|--------|-------|---------|
| FinancialPeriod | `financial_periods` | Accounting period with is_closed lock |
| MaintenanceChargeConfig | `maintenance_charge_configs` | Charge catalogue (9 types) |
| BillingCycle | `billing_cycles` | Named billing run |
| MaintenanceBill | `maintenance_bills` | Per-flat invoice (INV-2026-00001) |
| InvoiceLineItem | `invoice_line_items` | Per-charge breakdown with tax |
| PaymentReceipt | `payment_receipts` | Immutable payment record (RCP-2026-00001) |
| DueTracker | `due_trackers` | Rolling balance per flat (single source of truth) |
| PenaltyRule | `penalty_rules` | Configurable late-fee engine |
| PaymentAllocation | `payment_allocations` | How much of a recorded payment settled which bill |

## Workflow
```
1. Create FinancialPeriod
2. Configure MaintenanceChargeConfigs
3. Create BillingCycle with due_date
4. POST /billing/cycles/{id}/generate-bills
   → One MaintenanceBill per active flat
   → DueTracker updated atomically
5. POST /billing/bills/{id}/issue → ISSUED, resident notified
6. POST /billing/payments → receipt created, bill + due updated
```

## Bill FSM
```
DRAFT → GENERATED → ISSUED → PARTIALLY_PAID → PAID
                           → OVERDUE
                   → CANCELLED (any non-PAID)
```

## Key Validations
- Over-payment prevention (amount > outstanding → 422)
- Duplicate bill generation per cycle → 409
- Cancellation of PAID bill → 409
- Period close lock (is_closed → no modifications)

## Finance Readiness
- `tax_percent` per line item (GST-ready)
- `is_reversed` on receipts (bounced cheque)
- `advance_balance` on DueTracker
- `PenaltyRule`: flat/percentage/compound_daily calculation types

## Expense-driven budgets (`services/budget_suggestions.py`)
Each expense ledger in the accounts can be linked to the maintenance element it pays for
(`accounts.maintenance_element_id`; Security Charges → Security, Lift Maintenance → Lift Maintenance …
see `DEFAULT_ELEMENT_LINKS` in `accounts/services/chart_of_accounts.py`; standard ledgers are linked when
created, existing ones by migration `fc2d3e4f5a6b`, and the committee can change or clear any link).
Everything posted to a linked ledger — vendor bills, payment vouchers, journals — is that element's actual cost.
- `GET /billing/charges/{society}/budget-suggestions?months=` — last N months of net spend per element,
  annualised (a partial year is scaled up, not taken as a year) and converted to each charge head's basis
  (annual budget / ₹ per flat per month / ₹ per sq ft per month). Read-only; also lists expense ledgers with spend
  that no element covers.
- A charge head can switch on **budget from expenses** (`auto_from_expenses`, `expense_months` 1–36; needs a head
  made from an element and a fixed / per-sq-ft / budget basis). The maintenance calculator then bills it at the
  spend-derived rate instead of the typed amount, in both the preview and bill generation. With nothing spent in
  the window the typed amount is used and the preview warns.
- Bills already generated are never recalculated.

## Fines and additional charges on a flat (`services/flat_charges.py`)
`flat_charges`: a **fine** or **extra** charge on one flat with a title, reason, amount, effective date, and
optionally recurring with an end date. Manager and above add/cancel them (`/billing/flat-charges`); a member can
read their own flat's (`GET /flat-charges/flat/{id}`) and is notified when one is added.
- The calculator adds each applicable charge to the flat's bill: fines as a non-GST PENALTY line
  (`Fine — {title}`, kept out of the principal that interest is charged on, posted to the *Fines & Penalties*
  ledger), extras as an OTHER line that carries GST only when marked.
- A one-off charge is marked `billed` (with its bill) when the bill is generated and goes back to `active` if that
  bill is cancelled; a recurring one stays active and goes on every bill from its effective date until its end date
  or cancellation. Only an `active` charge can be cancelled (reason required); a billed one is reversed by
  cancelling the bill.
- Not built yet: charges derived from resident-entered details (vehicles, family members) and automatic parking-fine
  feeding.

## Numbers per society
Maintenance bill numbers (`INV-2026-00001`), receipts (`RCP-` / `OPS-`) and inventory item / asset codes (`INV-00001`, `AST-0001`) run within each society and are unique on `(society_id, number)` (migration `fb1c2d3e4f5a`). They were unique platform-wide, so a second society's first bill, receipt, item or asset failed. The next number is one more than the society's highest.

## Payments set off against open bills (`services/allocations.py`)
- A payment recorded for a flat (Payments → Record Payment) **settles the flat's open bills oldest first** (by due date): each bill's paid amount, outstanding and status (partially paid / paid) and the flat's `DueTracker` update, and one `PaymentAllocation` per bill records the set-off. The form shows beforehand how the amount will be applied; **One bill** applies it to a single chosen bill instead.
- What is left over is the member's **advance** (`DueTracker.advance_balance`): it is set off against the next bill when that bill is **issued**. Bills cancelled meanwhile put their set-off back into credit, which settles the flat's other open bills.
- A payment **rejected** at reconciliation releases its set-offs — the bills are unpaid again — and is set off again if it is later cleared. Released allocations stay on record with the reason.
- The bill's payment list, the receipt (each bill with the amount applied to it, and any advance) and the bill's receipts section on the next bill read the allocations.
- Payments recorded "on account" before this existed stay held until **Set off now** on the Payments list (`POST /billing/online-payments/society/{id}/apply`; `GET …/unapplied` counts them).

## Members' dues & defaulters (`services/defaulters.py`)
- Each flat's dues = outstanding on its issued bills, less any money paid but not yet set off (an advance, or an old on-account payment — set off against the oldest bills first), aged from each bill's **due date**: not yet due, up to 3 months, 3–6, 6–12, over 1 year.
- **Defaulter**: some dues outstanding longer than the limit after the due date — 3 months by default (the model bye-laws' three-month rule); 1, 6 or 12 months can be chosen.
- Per flat: member and phone, buckets, total, oldest due date, unpaid bills, last payment, last reminder.
- `GET /billing/defaulters/{society_id}?min_months=3&include_all=false&format=json|pdf` — the list; `include_all` lists every flat with dues; the PDF is "List of Defaulters as on <date>" on the letterhead, signed by the Hon. Secretary.
- `POST /billing/defaulters/{society_id}/remind` `{flat_ids?, min_months}` — app/push notification (module `billing_dues`, entity = flat) to members with a login; without `flat_ids`, every defaulter. The latest one is shown as "Reminded".
- Screen: Finance → Defaulters (form `defaulters`: Admin, committee, Manager), also linked from Accounts → Members' Ledger. CSV export in the app.

## RBAC
| Action | Roles |
|--------|-------|
| Generate bills, manage charges | Admin, Committee |
| Record payments | Admin, Committee |
| View own bills | Any authenticated |
| View outstanding/overdue reports | Admin, Committee |

## Changing a rate from a cycle (`services/billing_service.py: change_rate_from`)
A typed charge head has one amount and optional `effective_from` / `effective_to` dates. To change its amount from a
billing cycle onward, use `POST /billing/charges/{id}/change-rate` with `{from_date, default_amount}`:

- the head in force ends the day before `from_date`; a new head with the same settings starts on `from_date` at the
  new amount (returns `ended` and `started`);
- `from_date` must be the **start of an existing billing cycle** (create the cycle first), so no cycle is billed partly
  under each rate;
- refused for a head that starts on or after `from_date`, one that already ended, and heads whose amount is not typed
  here (follows the books, the parking form or a parking zone).

Rules that keep each cycle on one rate:

- **Preview warning:** if a cycle has two heads for the same thing in force, the preview warns "billed twice in this
  cycle" before the bills are issued. Creating a second head is still allowed (one element may have a fixed head and a
  separate expense head), so the preview warning is the check.
- Issued bills never change. An unissued cycle's bills use the heads as they are when it is regenerated.

## A society's own categories

`maintenance_categories` holds names a society adds beside the built-in `ChargeType` values
(`GET/POST /billing/categories`, `PATCH /billing/categories/{id}`; manager and above). Each **behaves like** one
built-in type (never `penalty`), fixed at creation. An element in one stores `category_id` and keeps the built-in type
in `category`, so bills and accounts need no special case. Choosing a built-in category clears `category_id`.
A switched-off category stays on its elements and takes no new ones.
A charge head carries the same pair (`charge_type`, `category_id`), taken from its element unless chosen on the head.
On the bill (PDF and summary) its lines are totalled under the category's own name instead of a standard bill head;
this is read when the bill is shown, so bills already made follow the head's current category. Amounts never change.

## Making and deleting a cycle's bills by flat

- `POST /billing/cycles/{id}/generate-selected` with `{"flat_ids": [...]}` makes the bills of the chosen flats only. Leave `flat_ids` out to make the bills of every flat that has none yet. A flat that already has a live bill in the cycle is refused when chosen (409, naming it), and skipped when all are asked for.
- Each flat's share of an actual-expense head is its share of the whole cycle's weight, so bills made in batches add up to what one full generation would give. Batches use `MaintenanceCalculator.whole_share`; the full generation and regenerate are unchanged.
- The cycle preview gives each flat's `interest`, so the app can ask about interest for just the flats chosen.
- `POST /billing/cycles/{id}/delete-bills` deletes the cycle's bills that were never issued or paid, and undoes what making them did (dues, one-off charges, interest, expense working). The cycle stays, so its bills can be made again. Refused (409) if any bill of the cycle has been issued or paid; cancel those instead.

## Excel download of a cycle's bills

`GET /billing/cycles/{id}/bills.xlsx` (Manager and above): Cycle Name, Flat No, Resident Name (as printed on the bill), Total, Paid, Outstanding, one row per bill in wing and flat order, with a totals row. Total is that cycle's bill only; earlier cycles' dues are on their own bills. Cancelled bills are left out.

## Choosing the bill date

`generate-bills` and `regenerate-bills` take `?bill_date=`, and `generate-selected` takes `bill_date` in its body. It is the date on the bills and on their entry in the accounts. It can't be later than today or after the cycle's due date (422). Left out, it is the cycle's start, or today if that is earlier; a regenerate without it goes back to that default. Interest on arrears is still counted up to the day of generation.

## Elements and charge heads: keeping them in step
An element holds a *default* calculation (basis and amount). A charge head is a **copy** taken when it is created, and the
bill uses the heads - so editing an element never changes a head already made. The Maintenance Elements page shows, per
element, whether its head bills the default:

| Marker | Meaning |
|---|---|
| Matches billing | the head bills the element's default |
| Differs from billing | the head's basis or amount is different (the note says which) |
| Actual expenses | the head bills each cycle's approved expenses, not a typed rate |
| Parking form | a parking-zone head, set in the Parking billing form |
| Own amount | the element has no default amount; the head's own amount is billed |
| No charge head | nothing bills this element yet |

**Update charge heads** (Elements page) lists the heads that differ - what each bills now and what the element says -
and copies the element's default onto the ones you tick. Future bills only. Actual-expense heads, parking-zone heads
and elements without a default amount are never changed by it. API: `GET/POST /billing/elements/{society}/head-sync`.


## Society maintenance sheets and the standard elements
Standard elements carry **no default amount** except the bye-law fund rates (repair 0.75%, sinking 0.25% of service
charges): a society's amounts come from its own approved sheet. `backend/scripts/load_maintenance_sheet.py <CODE>`
(dry run unless `--apply`) loads one such sheet (AR IANA Residency: annual budgets split equally over the flats;
Major Repair / Repair / Sinking funds as fixed ₹ per flat per month; water equal per flat) onto the society's charge
heads, and moves the Audit Fees, Legal Fees and Office & General Expenses ledgers to their own elements.
Standard elements added for such sheets: Major Repair Fund (credited to the Major Repair Fund ledger), Cleaning Material,
Main Gate Security, AC Maintenance, Legal Charges, Auditor Fees, Petty Cash (all credited to Service Charges) and Gym
(Amenities). Each has its own expense ledger linked (4113-4116 added for cleaning material, AC, gym, main gate).
Tower parking is entered in Parking billing, not by the script.

### Importing the sheet in the app (Maintenance Elements → Import sheet)
`POST /billing/elements/{society}/sheet-import?apply=false|true` (manager and above; multipart `sheet`, CSV or .xlsx,
first sheet only; `services/sheet_import.py`). The file needs a head column ("Expense / Fund Head") and an
"Annual Amount" and/or "Monthly Amount" column holding the society's totals. Reading stops at the TOTAL row, so a block
below it (tower parking) is ignored. Rows are matched to elements by name, then by wording (security, lift, water…), then by
a close spelling; unmatched rows are listed and skipped, never guessed. Fund elements get a fixed ₹ per flat per month
(annual ÷ 12 ÷ active flats); every other head the annual budget split equally. Amounts come from the sheet only, "budget
from expenses" is switched off, and an existing head of the element is updated rather than duplicated. `apply=false`
changes nothing (the standard elements it needs are created inside a savepoint and thrown away); `apply=true` re-reads the
file and makes the changes. An admin or committee member's apply also moves the Audit, Legal and Office expense ledgers
to their own elements when they still point at Service Charges. Heads tied to a parking zone are left to Parking billing.

## Correcting an advance payment

`PUT /billing/online-payments/{id}` (society admin) edits the date, amount, mode, reference, bank and notes of a payment
with no live set-off against a bill. Except for a notes-only change, the receipt voucher is cancelled (reversed if its
year is closed) and posted again, any bank statement match is undone and a non-cash payment returns to pending. The
receipt number stays. A payment already set off is refused (409); its date is corrected with
`PATCH /billing/online-payments/{id}/date`.

## Advance on the printed bill

`services/advance_on_bill.py`. An advance (money paid on account before the bill) is still set off when the bill is
issued; the printed bill and the bill screen now take it off the payable amount. It shows in "Arrears/Advances" as a
minus figure, or on its own "Less: Advance adjusted" line when there are arrears too, with a table per receipt of the
bills it was adjusted in up to this one, their total and the balance. A bill not yet issued shows what issuing it will set off. A payment made against the bill, or
received after it, is not an advance.

## Emailing bills from the society's Gmail (`services/bill_email.py`, `routes/bill_email.py`)
A background sender (`services/bill_email_queue.py`) delivers queued mail; there is no bulk screen yet.

| Call, under `/api/v1/billing/email-settings/{society_id}` | Who |
|---|---|
| `GET` (never returns the password) | manager and above of the society, platform admin |
| `PUT` (leave `app_password` out to keep it; a new address needs a new one) | Society Admin, platform admin |
| `POST /test` (one a minute; the message goes to the caller's own email) | Society Admin, platform admin |
| `DELETE` (removes the password, cancels queued mail) | Society Admin only |

- Access is checked by role name and the platform-admin flag, so granting `admin` in the Permission Matrix gives nothing here.
- The server is always `smtp.gmail.com:587` with a verified STARTTLS connection. `EMAIL_CREDENTIALS_KEY` must be set.
- Saving, testing and removing write an audit entry (module `billing_email`), or do not happen.

### Sending one bill (`services/bill_email_send.py`)
| Call, under `/api/v1` | Who |
|---|---|
| `POST /billing/bills/{bill_id}/email` (empty body; a resend sends `resend_of`, `reason`, `confirm: true`) | manager and above, platform admin |
| `POST /billing/email-logs/{log_id}/retry` (failed sends only) | manager and above, platform admin |
| `GET /billing/cycles/{cycle_id}/email-log` | manager and above, platform admin |
| `GET /billing/cycles/{cycle_id}/email-preview` (optional `wing_id`; counts only) | manager and above, platform admin |
| `POST /billing/cycles/{cycle_id}/email` (optional `wing_id`, `bill_ids`) | manager and above, platform admin |
| `POST /billing/cycles/{cycle_id}/email/retry-failed` (failed first sends only) | manager and above, platform admin |
| `PUT /residents/{id}/bill-email-preference` | the resident; office, with a reason, for a resident with no login |
| `PUT /residents/{id}/billing-recipient` | Society Admin or committee, never on their own record |

- Sends `ISSUED`, `PARTIALLY_PAID`, `OVERDUE` or `PAID` bills, with the PDF attached, when the account is turned on.
- Goes to the flat's primary owner; if that owner opted out or has no usable email, to one authorised co-owner. Never to tenants or family. Otherwise the send is `skipped` with the reason.
- Bulk takes issued, part paid and overdue bills (paid ones are sent singly) and leaves alone any sent, waiting, failed or `unconfirmed`.
- Mails of one society go a few seconds apart, up to its daily limit in any 24 hours. A network or temporary 4xx failure is retried three times; a used-up Gmail quota defers the queue a day; a wrong App Password pauses it until someone asks again or a test passes.
- A bill is not sent twice by accident: a repeat request returns the existing send. `unconfirmed` (connection lost while sending) is repeated only by a confirmed resend.
- The flag is cleared, and audited, when the resident moves out, is removed, or stops being an owner or co-owner.

## Credit notes

`services/credit_notes.py` (`credit_notes`, `credit_note_adjustments`). A credit to one flat against a billed charge.

- Status: `pending` → `approved` or `rejected`; `approved` → `cancelled`. Never deleted.
- The creator can't approve it, and nobody can approve one for their own flat.
- Approval posts a journal: Dr the charge's ledger (and GST Payable for its GST share), Cr Members' Dues (flat).
- It is set off against the flat's unpaid bills, oldest first, and the rest when the next bill is issued, before the
  member's own advance. It is not a payment: no receipt, no bank or cash entry.
- Cancelling a bill returns what was set off on it to the note. Cancelling a note voids its journal and the bills owe
  the amount again.
- The amount can't exceed what was billed for that head in open financial years, less earlier credit notes.
- Billing totals that add up `paid_amount` ("collected") include what credit notes settled.
