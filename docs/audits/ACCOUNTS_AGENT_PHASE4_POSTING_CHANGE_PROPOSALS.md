# Accounts Agent — Phase 4: proposed posting changes (NOT implemented)

You asked for these two to be proposed only. No posting code was changed. Each needs your explicit approval first.

## P3-01 — give `payroll_payment` a lookup-able source id

**Today** (`accounts/services/postings.py::post_payroll_payment`): `source_id = uuid5(NAMESPACE_OID, "payroll-payment:" + sorted payslip ids)`.
It makes the posting idempotent but is not a row id, so the agent cannot verify the source (`R-SRC-02/03` skip it).

**Proposal.** Keep the idempotency key as it is, and put a real row id in `source_id`: the smallest payslip id of the batch (a
`PayrollPayslip` row, which has a society through its run). `SOURCE_MODELS` then gets `payroll_payment → PayrollPayslip`
and the society comparison works.

**Why it is not a drop-in change.**
* `active_voucher("payroll_payment", source_id)` is the duplicate guard. Changing the id changes the guard: **already-posted
  payment vouchers keep the old uuid5 id** and would no longer be found, so a repeat call could post a second voucher for an
  already-paid batch. Safe only with either (a) a one-off data backfill of existing vouchers' `source_id` (a data migration, and
  it edits existing financial records), or (b) a guard that accepts both ids for a transition period.
* A batch of several payslips is identified by its smallest payslip id only; two batches that share their smallest payslip would
  collide. That is impossible today (a payslip is paid once) but should be enforced by a test.

**Recommendation.** Option (b), no backfill: the guard looks up both the new and the old id; new vouchers carry the payslip id;
old vouchers stay as they are and remain unverifiable (listed in `UNVERIFIABLE_SOURCES`). Risk: low-medium; touches one function
and its tests in `tests/payroll`.

## P3-03 — require a vendor on a manual Sundry Creditors line

**Today** (`AccountsService._manual_lines`): a vendor is *refused* anywhere except on Sundry Creditors, but a Sundry Creditors
line without a vendor is *accepted*. The agent flags it as `R-SUB-05` (suspected).

**Proposal.** In `_manual_lines`, after the existing vendor check:

```python
if account.id == creditors.id and not e.get("vendor_id") and not data_vendor_id:
    raise HTTPException(422, f"Choose the vendor for the {account.name} line")
```

(the voucher-level `vendor_id` must be passed in, as `create_manual_voucher` already resolves it).

**Risks.**
* Hand-made journals that adjust Sundry Creditors in total (opening balances, write-backs, rounding) would be refused; the
  accountant would have to pick a vendor or use the vendor ledger. That is the intended effect but it is a workflow change.
* Existing vouchers are unaffected; only new entries are refused. Editing an old voucher that already has a vendor-less
  creditors line would be refused until a vendor is chosen.
* Tests to add: refusal, acceptance with a line vendor, acceptance with the voucher vendor, edit of an old voucher.

**Recommendation.** Approve only if the Treasurers confirm no routine entry posts to Sundry Creditors without a vendor; otherwise
keep `R-SUB-05` as the safety net (current state).
