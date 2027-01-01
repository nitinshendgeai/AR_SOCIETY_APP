# Shifting charges

A tenant moving into (inward) or out of (outward) a flat. Each movement is its own request and, once collected, its own
receipt. The flat's owner pays. Module: `backend/app/modules/shifting`, API under `/api/v1/shifting`.

Status: the backend is built (requests, approval, collection, receipts, posting, registers and the checks against
charges already billed). The screens are described in `docs/ui-ux/phases/07-shifting-charges.md`.

## Settings

`PUT /shifting/settings/{society_id}` (committee or admin) saves the inward and outward amounts (default ₹5,000 each).
The first save makes the income group **Shifting Charges Received** with the ledgers **Inward Shifting Charges** and
**Outward Shifting Charges**. A same-named income ledger already elsewhere is moved into the group only with
`move_existing_ledgers: true`. GST cannot be switched on until the tax set-up and GST reporting are verified.

## Requests

`submitted → approved → paid` (or `collected_on_bill`), or `rejected` / `withdrawn`. Numbered `SHF/<year>/0001` per society. One open request per flat
and direction. The amount is copied from the settings when the request is made.

| Action | Who |
|---|---|
| Make, change, withdraw | The flat's owner or co-owner (own flat), or `shifting_create` |
| Withdraw once approved | `shifting_create` |
| Approve, reject | `shifting_approve`, and not the person who made or changed the request |
| See | Any `shifting_*` permission: the whole society. Otherwise: own flats only |

Default grants: `shifting_view`/`create` to admin, committee and Manager; `approve` to admin, Chairman, Secretary and
Treasurer; `collect` to admin, Treasurer and Manager; `cancel` to admin and committee. Tenants and Accounts Entry have
none. Supporting documents: up to 5 PDFs or pictures of 8 MB each.

## Collection, receipt and posting

`POST /shifting/requests/{id}/payment` (`shifting_collect`): an approved request, its full amount, once. Cash, UPI, bank
transfer, cheque, NEFT or RTGS; anything but cash needs a reference. The receipt number comes from the society's one
`RCP-<year>-` series. The receipt and its voucher (`source_type = shifting_payment`: Dr cash or bank, Cr the inward or
outward ledger, no flat tag) are saved together or not at all. A date in a closed year posts on the first open day.

Receipt PDF: `GET /shifting/payments/{id}/receipt.pdf`, or `GET /billing/receipts/{number}/pdf`. For the office and
the flat's owner, not the tenant. Printing posts nothing.

Two separate statuses:

- `receipt_status`: `issued` or `cancelled`.
- `posting_status`: `posted`, `pending_verification`, `rejected`, `not_posted`, `cancelled` or `reversed`. An Accounts
  Entry collector's voucher waits for the Committee Treasurer, and is approved or rejected under Accounts; the receipt
  is marked until then. A rejected one is put right by cancelling the receipt and collecting again.

`POST /shifting/payments/{id}/cancel` (`shifting_cancel`, with a reason) cancels the voucher, or reverses it in the open
year if its year is closed, and returns the request to `approved`. Such a request does not block the flat's next one.

## Charges already on maintenance bills

A bill line, or a charge waiting for the next bill, that reads like shifting ("In & Out", "shifting", "move-in") blocks
collection of an approved request until it is settled, under `/shifting/requests/{id}/billed`. Bills are never changed.

| Bill | What happens |
|---|---|
| Linked, fully paid, every payment reconciled | `close`: status `collected_on_bill`, no receipt |
| Linked, paid but a payment not reconciled | Reconcile it in Billing first |
| Linked, part paid | Accounts (`shifting_collect`) says, with a note, whether the part paid covers the charge |
| Linked, unpaid | Stays outstanding on the bill; cannot be closed or collected here |
| Linked, later cancelled | Collect here |
| Not this request's charge | `dismiss` with a reason |

Settling needs `shifting_collect` or `shifting_approve`, and not the person who made or changed the request. `reopen`
returns a closed request to `approved` if its bill is no longer paid. The wording only finds candidates: a line worded
differently can still be linked by id.

The two shifting ledgers can't be chosen for flat charges or charge heads. A new flat charge worded like shifting gets a
`warning` in the response. `GET /shifting/flats/{flat_id}/unpaid` is for warnings; nothing blocks a move.

## Registers

`GET /shifting/register/{society_id}` (`shifting_view`): `view=date|flat|ledger`; `format=json|pdf|xlsx|csv`; filters
`fy`, `date_from`, `date_to`, `wing_id`, `flat_id`, `owner`, `tenant`, `shifting_type`, `ledger_id`, `receipt_number`,
`status`. Totals count receipts that stand. Without a flat, owner, tenant, wing, receipt or status filter it also
compares each ledger with the receipts, showing other entries in the ledger separately. Charges closed on a maintenance
bill are not in the shifting totals.

`GET /shifting/billed/{society_id}` lists shifting charges raised on maintenance bills. Shifting receipts also appear in
the accounts receipts register.

## Screens and who sees them

Form codes `shifting` (admin, committee, manager) and `my_shifting` (Resident) control the menu, the route guard and
the Forms Matrix (migration `e9c4f6a1b3d5`). An Accounts Entry user given a shifting permission also needs the
`shifting` form granted to their role. `GET /shifting/me` says what the signed-in person may do, the amounts and the
flats to choose from; `GET /shifting/flats/{flat_id}/people` gives the owner and tenants. Not in the field APK.
