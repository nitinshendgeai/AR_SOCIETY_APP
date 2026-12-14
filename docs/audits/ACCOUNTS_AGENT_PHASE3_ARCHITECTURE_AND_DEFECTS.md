# Accounts Agent — Phase 3: investigation, architecture and defect analysis

Scope approved: P1-04, P1-05, P1-06, P1-07 only. Agent-side change only. No posting logic, voucher generation, migration,
Flutter or data change.

## 1. Investigation: what the app really posts

I traced each flow from the posting hook to the voucher lines (`accounts/services/postings.py`,
`developer_advance/services/{ledger,batches,recovery,adjustment}.py`, `parking/services/parking_service.py`,
`amenity/services/amenity_service.py`).

| Flow | Voucher(s) it posts | Flat tag on | Vendor tag | `source_type` / `source_id` |
|---|---|---|---|---|
| Parking fine | **None of its own.** The fine becomes a `FlatCharge` (`source_type="parking_violation"`), which reaches the books through the flat's next *maintenance bill*. | Members' Dues (bill voucher) | – | bill voucher: `maintenance_bill` / bill id |
| Developer maintenance advance | Opening batch: Dr Developer Advance Recoverable / Cr Resident Advance Liability, per flat. Adjustment against a bill: Dr Liability, Cr Members' Dues. Recovery: Dr bank, Cr Recoverable (or Cr Unapplied clearing, which has **no** flat). Allocation of an unapplied recovery, settlement, reversal. | Recoverable, Liability, Members' Dues | – | `developer_advance_opening`/batch id, `_adjustment`/adjustment id, `developer_recovery`, `_recovery_allocation`, `developer_settlement`/recovery id; `developer_advance_reversal` reuses the **original's** source id |
| Advance receipt (payment above the bill) | One receipt: Dr bank; Cr Members' Dues (applied part); **Cr Advance Maintenance (unapplied part)** | Members' Dues **and Advance Maintenance** | – | `online_payment` / submission id |
| Advance set-off when the next bill is issued | Journal: **Dr Advance Maintenance** / Cr Members' Dues | **both lines** | – | `advance_allocation` / `PaymentAllocation.id` |
| Amenity deposit and refund | Receipt Dr bank / Cr Amenity Deposits Held; refund Dr Held / Cr bank (+ Cr Amenities Income for what is kept). Booking charges go through a bill. | none | – | `amenity_deposit`, `amenity_deposit_refund` / booking id |
| Vendor invoice and payment | Cr / Dr Sundry Creditors | – | **always set** on the creditors line | `vendor_invoice`, `vendor_payment` |
| Manual voucher | `_manual_lines` demands a flat on Members' Dues and refuses a flat anywhere else; refuses a vendor anywhere except Sundry Creditors, but **does not require** a vendor on Sundry Creditors. | – | optional | none |

Expected detection behaviour that follows:

* A flat tag on Advance Maintenance or the developer-advance control ledgers is **normal**; on any other ledger it is wrong.
* Every source type above except two has a source row with a `society_id`; those are checkable.
  * `payroll_payment`: the id is a uuid5 of the paid payslip ids, not a row id: **cannot be looked up**.
  * `developer_advance_reversal`: carries the original voucher's source id, whatever its type: **cannot be looked up**
    (the reversal rules `R-REV-*` already judge it).
  * `amenity_booking`, `amenity_booking_extra`, `parking_violation` appear in `MEMBER_VOUCHER_SOURCES` only; no voucher is
    ever posted with them, so there is nothing to check.
* A Sundry Creditors line without a vendor can arise from a hand-made voucher; the app does not forbid it, so the right
  class is *strongly suspected*, not *confirmed*.

## 2. Defects, before and after

### P1-04 — `R-SUB-02` false positives on advance receipts and set-offs

* **Before:** `R-SUB-02` fired on every flat-tagged line whose ledger was not Members' Dues. Real flow (pay ₹6,000 against ₹5,000
  due, then issue the next cycle): both the `online_payment` receipt and the `advance_allocation` journal raised a CONFIRMED
  *medium* finding. Developer-advance vouchers would have raised it too.
* **After:** flat tags are accepted on `members_dues`, `advance_maintenance`, `developer_advance_recoverable`,
  `resident_advance_liability` (`FLAT_TAGGED_KEYS` in `services/rules.py`). A flat on bank, expense, etc. is still `R-SUB-02`;
  a foreign flat is still `R-SUB-03` on any ledger. Same real flow: **no** structural finding on any voucher.

### P1-05 — no source validation for the other automatic postings

* **Before:** `SOURCE_MODELS` knew 13 types. A voucher claiming `advance_allocation` (or amenity / developer types) with an
  invented `source_id` raised nothing; the same voucher as `maintenance_bill` raised `R-SRC-02`.
* **After:** 8 more types are checked (`advance_allocation` → `PaymentAllocation`; `amenity_deposit`, `amenity_deposit_refund`
  → `AmenityBooking`; `developer_advance_opening` → batch; `_adjustment` → adjustment; `developer_recovery`,
  `_recovery_allocation`, `developer_settlement` → `DeveloperRecovery`). Missing source → `R-SRC-02`, source in another society
  → `R-SRC-03`. The two unlookable types are listed in `UNVERIFIABLE_SOURCES`. A test reads the posting code and fails if a
  new `source_type` is added without being checked or listed, so none can be forgotten again.

### P1-06 — Sundry Creditors line without a vendor

* **Before:** Dr Sundry Creditors / Cr Bank with no vendor was silent.
* **After:** new rule `R-SUB-05` (*strongly suspected*, medium, confidence 0.8). Not raised when the voucher itself names the
  vendor (a manual payment does), nor on a reversal (judged by `R-REV-*`). The vendor invoice/payment postings always tag the
  vendor and are clean. No automatic correction can be derived for it (the proposal API answers 422); a person reviews it.

### P1-07 — 17 rules without tests

All 17 now have a positive test (fires on a deliberately wrong voucher) and a negative one (silent on the valid voucher):
R-BAL-02, R-ACC-01/02, R-SUB-01/02/03/04, R-VND-02/03, R-FY-01/02, R-SRC-01/02/03, R-REV-01/02/04, plus R-SUB-05.
`R-REV-01` is unreachable on a healthy database (foreign key), so it is tested in memory with autoflush off.

## 3. Design notes

* One module changed: `accounts_agent/services/rules.py`. Detection only: the agent still never writes to a voucher, entry or
  account; the new rules go through the same finding → proposal → maker–checker path as before.
* No change to severity or class of any existing rule except that `R-SUB-02`'s title/recommendation text now says "member
  ledgers" instead of "Members' Dues".
* Residual risk is listed in `ACCOUNTS_AGENT_PHASE3_REMAINING_DEFECTS.md`.
