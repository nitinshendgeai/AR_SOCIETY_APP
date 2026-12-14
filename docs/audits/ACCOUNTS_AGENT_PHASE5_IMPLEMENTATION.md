# Accounts Agent — Phase 5: the two posting changes

Approved by your instruction "Start Phase 5 with the posting changes" (the proposals are in
`ACCOUNTS_AGENT_PHASE4_POSTING_CHANGE_PROPOSALS.md`). No migration, no Flutter, no data edit.

## P3-01 — payroll payment source id

**Before:** `source_id = uuid5("payroll-payment:" + sorted payslip ids)`; the agent could not look it up.
**After** (`accounts/services/postings.py::post_payroll_payment`): `source_id` = the smallest payslip id of the batch (a real
`Payslip` row, which has a society). The duplicate guard accepts **both** ids:

```python
legacy_id = uuid5(...)                                   # as before
source_id = min(payslip ids, key=str)
if active_voucher("payroll_payment", legacy_id) or active_voucher("payroll_payment", source_id): return None
```

* Vouchers already in the books keep their uuid5 id and still block a second posting of the same batch (tested). **No backfill,
  no existing record edited** — this is option (b) of the proposal.
* Two batches cannot share a payslip (`PayrollRunService.pay` only targets unpaid payslips and marks them paid), so the smallest
  payslip id identifies a batch.
* Agent (`rules.py`): `payroll_payment → Payslip` is now in `SOURCE_MODELS`. A found payslip of another society → `R-SRC-03`.
  A source that is **not found** is not reported for this type (`LEGACY_ID_SOURCES`), because older vouchers legitimately carry
  the hash. The remaining blind spot — a *new* voucher whose payslip was deleted — is accepted and listed below.

## P3-03 — vendor on every manual Sundry Creditors line

**Before:** only a payment that *debits* Sundry Creditors had to name a vendor (`_assert_not_a_billed_payment`); a receipt or
journal line on the ledger could omit it (the agent's `R-SUB-05` flagged those as suspected).
**After** (`AccountsService._manual_lines`): any manual line on Sundry Creditors without a vendor is refused with the same
message the payment case already used ("Choose the vendor on the … line — what is owed is kept vendor by vendor"). The same
method is used by edits, so an old vendor-less voucher cannot be re-saved without choosing a vendor.

* A vendor named only on the *voucher* does not satisfy the line (that was already so for payments); the line itself is tagged,
  which is what keeps the vendor sub-ledger right.
* Bank reconciliation refuses Sundry Creditors lines already, and recurring expenses post to expense ledgers, so those callers
  are unaffected (their suites pass).
* The agent's `R-SUB-05` stays as the safety net for vouchers that already exist or arrive by import.

## Behaviour changes you should know about
* A Treasurer who used a **journal or receipt** to adjust Sundry Creditors in total (write-back, rounding, opening) must now pick
  a vendor for each such line. This is the intended effect of P3-03.
* New payroll payment vouchers show a payslip id in their source field instead of a hash; nothing in the app reads that field
  except the agent.

## Changed files
`backend/app/modules/accounts/services/{postings.py, accounts_service.py}`, `backend/app/modules/accounts_agent/services/rules.py`,
`.github/workflows/backend-ci.yml`, tests `test_phase5_posting.py` and `test_phase5_posting_pg.py`, `docs/CHANGELOG.md`,
`docs/audits/ACCOUNTS_AGENT_PHASE5_*.md`.
