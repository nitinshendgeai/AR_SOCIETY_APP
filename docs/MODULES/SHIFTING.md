# Shifting charges

A tenant moving into (inward) or out of (outward) a flat. Each movement is its own request and, once collected, its own
receipt. The flat's owner pays. Module: `backend/app/modules/shifting`, API under `/api/v1/shifting`.

Status: requests, approval, collection, receipts and posting are built. Reports, the checks against charges already
billed on maintenance bills, and the screens are not built yet.

## Settings

`PUT /shifting/settings/{society_id}` (committee or admin) saves the inward and outward amounts (default ₹5,000 each).
The first save makes the income group **Shifting Charges Received** with the ledgers **Inward Shifting Charges** and
**Outward Shifting Charges**. A same-named income ledger already elsewhere is moved into the group only with
`move_existing_ledgers: true`. GST cannot be switched on until the tax set-up and GST reporting are verified.

## Requests

`submitted → approved → paid`, or `rejected` / `withdrawn`. Numbered `SHF/<year>/0001` per society. One open request per flat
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
