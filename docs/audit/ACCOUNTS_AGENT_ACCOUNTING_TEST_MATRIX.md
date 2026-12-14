# Accounts Agent — Accounting Test Matrix

**Audit date:** 14 Dec 2026 · audit only, no code changed. "Executed" means a test or scenario ran in this audit session (results in §6 of the
current-state audit). "Not executed" means I only read the code.

Evidence sources used in this matrix:

| Tag | What it is |
|---|---|
| **SUITE** | an existing pytest test, run in this audit (SQLite temp DB, as CI does) |
| **PROBE** | a new read-only observation test written for this audit: `docs/audit/accounts_agent_probes/test_audit_probes.py` (P01–P07) |
| **PG-E2E** | a scenario run against a throw-away PostgreSQL 16 database built with the app's own migrations: `docs/audit/accounts_agent_probes/e2e_pg.py`, output `e2e_pg_output.json` (S1–S6) |
| **CODE** | read from source, not executed |

## 1. Automatic business postings (not Accounts Agent entries)

These are posted by `accounts/services/postings.py::AccountPostings`, from billing/vendor/amenity actions, **without the agent**. The
agent only *observes* them (outbox event → Engine A rules). Every hook runs in a savepoint and never fails the business action; a failed
posting is stored in `accounting_posting_errors` and `sync_society` catches up (CODE).

| # | Business event | Voucher type | Debit | Credit | Flat/entity link | Duplicate prevention | Source link | Tax / fund treatment | Evidence | Classification |
|---|---|---|---|---|---|---|---|---|---|---|
| A1 | Maintenance bill issued — `post_bill` | `bill` (BV) | Members' Dues (flat) = bill total + penalty | each bill line's configured ledger / charge-head ledger; `gst_payable`; `interest_on_arrears`; `round_off` (±) | flat on the Members' Dues line | `active_voucher("maintenance_bill", id)` returns early | `source_type=maintenance_bill`, `source_id`, reference = invoice no. | GST to payable; funds credited through the charge head's element ledger | CODE; SUITE `tests/accounts_agent/test_bill_posting.py`, `test_bill_consistency.py`, `tests/accounts/test_standard_posting_rules.py` | Implemented and verified (as far as the suites go) |
| A2 | Bill cancelled — `cancel_bill` | cancels BV | — | — | — | cancels the active voucher for the source | — | — | CODE; SUITE (billing) | Implemented and verified |
| A3 | Member payment received — `post_receipt` / `post_online_payment` | `receipt` (RV) | Cash in Hand (cash) or default bank | Members' Dues (flat) | flat | `active_voucher` | `payment_receipt` / `online_payment` | none | CODE; SUITE `test_member_receipt_guard.py`, `tests/billing/test_payment_*` | Implemented and verified |
| A4 | Online payment bounced/rejected | cancels RV | — | — | — | — | — | — | CODE; SUITE | Implemented and verified |
| A5 | Advance applied to a bill — `post_advance_allocation` | `journal` | Advance from members (flat entity) | Members' Dues (flat entity) | flat | `active_voucher("advance_allocation")` | `advance_allocation` | — | CODE; SUITE `tests/accounts/test_member_advances.py` | Implemented and verified |
| A6 | Amenity deposit taken / refunded | RV / PV | per `post_amenity_deposit(_refund)` | deposit liability | booking | `active_voucher` | `amenity_deposit(_refund)` | — | CODE; amenity tests | Implemented, not independently verified here |
| A7 | Vendor bill booked — `post_vendor_invoice` | `purchase` (PU) | expense head (bill's own, else by vendor category) = taxable (or gross if GST not claimable); GST input CGST/SGST/IGST if ITC eligible | TDS payable; Sundry Creditors (vendor) = gross − TDS | vendor on creditor line | `active_voucher("vendor_invoice")`; raises if taxable+GST ≠ total or GST split mismatch | `vendor_invoice` | **GST and TDS** | CODE; SUITE `tests/accounts/test_tds_ledger.py`, `test_vendor_link_and_auto_codes.py`, vendor suite | Implemented and verified |
| A8 | Vendor paid — `post_vendor_payment` | `payment` (PV) | Sundry Creditors (vendor) = payment amount | Cash/Bank = amount − TDS; TDS payable | vendor entity | `payment.is_reversed` or `active_voucher` | `vendor_payment` | TDS section in narration | CODE; SUITE vendor + accounts | Implemented and verified |
| A9 | Vendor payment reversed | cancels PV | — | — | — | — | — | — | CODE; SUITE | Implemented and verified |
| A10 | Developer-advance movements | vouchers via `developer_advance/services/ledger.py` | per movement | per movement | flat/batch | per source | `SRC_*` | — | `tests/developer_advance` (not in the audit run set) | Implemented, not verified here |
| A11 | Recurring expenses, petty cash, bank reconciliation postings, year-end closing (`closing`, YC) | various | — | — | — | — | — | — | SUITE `tests/accounts/test_recurring_expenses.py`, `test_petty_cash.py`, `test_bank_reconciliation_*.py`, `test_reports.py` | Implemented and verified (suite) |
| A12 | **Not posted automatically** (no voucher hook exists): payroll/staff salary, levy collections, share capital, fixed-deposit register, parking fines, **depreciation** (computed for the Treasurer, who enters it) | — | — | — | — | — | — | — | CODE: `grep voucher` finds no mention in `payroll`, `staff`, `levy`, `shares`, `fd_register`, `parking`; `depreciation.py` docstring says it is "entered as a voucher" by the Treasurer | **Not implemented** (as an automatic posting) |

## 2. Accounts Agent entries (distinct from §1)

| # | Pathway | What it creates | Control | Evidence | Classification |
|---|---|---|---|---|---|
| B1 | `POST /accounts-agent/entries/draft` with `save=true` | a **manual voucher kept pending approval** (`keep_pending=True`), note "Drafted by the Accounts Agent: check it, then another admin or committee member approves it" | manager-and-above; approval by another person | CODE `assist/entries.py::draft`; SUITE `test_accounting_skill.py`, `test_entry_correctness.py` | Implemented and verified |
| B2 | `POST /accounts-agent/entries/record` (member receipt / vendor-bill payment, after `confirm`) | **real business postings** through `BillingService.create_online_payment_submission` / `VendorService_.pay_bills` — the same flow and controls as the office screens, so it lands in §1 rows A3/A8 | manager-and-above; refuses without `confirm`; non-cash needs a UTR | CODE `assist/entries.py::record`; SUITE `test_entry_correctness.py` | Implemented and verified |
| B3 | Correction proposals (`cancel_voucher`, `edit_voucher`) | cancels/edits a **manual** voucher through `AccountsService.cancel_manual_voucher` / `update_manual_voucher` | admin/committee; stale + closed-year + maker–checker (see §4) | PG-E2E S2, S3, S6; SUITE `test_auto_correction.py`, `test_remediation_legal_approval.py` | Implemented and verified (one gap, AA-09) |
| B4 | Proposals on **auto-posted** vouchers | `source_review` — acknowledged only, *never* edits the books | — | CODE `proposals.py::create_proposal` (`if v.source_type:` branch), `approve_proposal` | Implemented and verified (code + suite) |
| B5 | Compliance-scan findings | `remediation` proposals: **non-executable**, approval only records a decision | admin/committee | CODE `proposals._remediation`; SUITE `test_remediation_legal_approval.py` | Implemented and verified |

## 3. Entry-verification scenarios (brief §3)

Result column: **Detected** · **Missed** · **Prevented** (the accounting service refuses it) · **n/a**.

| # | Scenario | Rule / control that should respond | Evidence & result | Verdict |
|---|---|---|---|---|
| V1 | Receipt on the **wrong flat** | `A-MAR-01` (ledger credit not explained by the flat's bills; lists manual receipts and possible payers) | SUITE `test_remediation_detection.py::test_d04_receipt_on_the_wrong_flat_is_detected_with_evidence` — detected only at **scan** time, class *suspected*, never asserted as an error, books untouched | Detected (scan, advisory) |
| V2 | **Duplicate vendor payment** (same date, lines, reference) | `R-DUP-02` (confirmed), auto-prepared `cancel_voucher` proposal | PG-E2E S1: finding `R-DUP-02` HIGH `confirmed_validation_failure`, one PENDING executable proposal, created_by NULL | Detected |
| V3 | Duplicate payments with a different/empty reference, vendor tag removed | `R-DUP-03/04` (suspected) | SUITE `test_remediation_detection.py` (D-01/D-02) | Detected (suspected) |
| V4 | **Duplicate member receipts** — same transaction ref | `A-RCP-DUP-01` | CODE `compliance.py::chk_duplicate_receipts` (only `PaymentReceipt` with a non-empty `transaction_ref`, same flat+amount); SUITE | Detected (limited) |
| V5 | **Duplicate member receipts** — same flat, amount, date, *different* references (manual vouchers) | none | **PROBE P03**: second receipt of ₹3,000 on the same flat/date → Engine A returned `[]` | **Missed** (AA-06, Low) |
| V6 | Receipt/payment with **no reference or narration** (missing supporting detail) | none for manual vouchers (`A-VEN-DOC-01` exists only for vendor invoices) | **PROBE P04**: receipt with empty narration and no reference → `[]` | **Missed** (AA-07, Low) |
| V7 | **Wrong ledger** posting | `S-MAP-01` (vendor's usual ledger), `R-TYPE-01`, `R-SUB-02/04` | SUITE `test_detection.py::test_incorrect_ledger_mapping_for_a_vendor`, `test_entry_correctness.py` | Detected |
| V8 | **Missing supporting document** on a vendor payment/invoice | `A-VEN-DOC-01`, `R-SRC-01/02/03` (auto-posting without a source) | SUITE `test_legal_compliance.py`, `test_detection.py` | Detected (vendor / auto-posted only) |
| V9 | **Incorrect amount** (outlier vs the society's own history) | `S-AMT-01/02`, `R-AMT-LIM-01` (young society) | SUITE `test_detection.py`; PROBE P01 (`R-AMT-LIM-01` fired on ₹1.5 lakh) | Detected (statistical → informational/strong only, never auto-corrected) |
| V10 | **Incorrect accounting date** — far-future / far-past | service refuses | **PROBE P07**: a voucher dated 900 days ahead → `422 "The voucher date … looks wrong. Use a date from 01 Jan 2000 to 30 Mar 2028."`; SUITE `tests/accounts/test_input_validation.py` | Prevented |
| V11 | Voucher date vs financial year / **closed year** | `R-FY-01/02`; `AccountsService.assert_open` on create, edit, cancel | CODE (`accounts_service.py` lines 401, 806–807, 911); SUITE `test_books_integrity.py`, `test_voucher_edit_print.py`, `test_reports.py` | Prevented (and detected if forced in) |
| V12 | **Incorrect fund usage** (spend from a fund ledger without authority, or past its balance) | `L-FND-USE-01/02`, `A-FND-BAL-01`, `L-EXP-RES` | **PROBE P06**: ₹40,000 paid from the Sinking Fund → `L-FND-USE-01` and `A-FND-BAL-01` raised on scan | Detected (advisory/potential) |
| V13 | **Member advance** posted wrongly / **unadjusted advance** | `A-ADV-01/02` | SUITE `test_residential_checks.py`, `test_remediation_detection.py` | Detected |
| V14 | **Incorrect opening balance** (e.g. ₹9,87,654 set on Members' Dues) | none | **PROBE P05**: opening balance changed from 0.00 to 987654.00 on the Members' Dues control ledger → scan findings unchanged (`L-AUD-01`, `L-CAL-01`, `L-SRC-BYL-01`, `L-SRC-CON-01`) | **Missed** (AA-04, Medium) |
| V15 | **Wrong reversal** (non-mirror, double, foreign) | `R-REV-01…04` | SUITE `test_detection.py` | Detected |
| V16 | **Incorrect journal** — unbalanced / no narration | `R-BAL-01…04`, `R-JRN-01`; service refuses unbalanced | SUITE `test_detection.py` | Detected / Prevented |
| V17 | **Journal credit to Members' Dues** (waiver / write-off shape) | none in Engine A; indirectly `A-MAR-01` at scan | **PROBE P02**: ₹5,000 journal Cr Members' Dues (flat 1) → Engine A `[]`; scan raised `A-MAR-01` (suspected) | Partially detected (AA-05, Medium: no authority check) |
| V18 | **Large cash payment** (cheque-threshold type control) | none | **PROBE P01**: ₹1,50,000 Cr Cash in Hand → only `R-AMT-LIM-01`; no cash/cheque finding | **Missed** (AA-03, Medium) |
| V19 | **Cross-society** access — agent endpoints, proposals, findings | `_sid`, `_get_*` society scoping | PG-E2E S2: approving society A's proposal as society B's admin → **404**; S5: A and B finding id sets disjoint; S1: no B findings from A's duplicates; SUITE `test_api_security.py`, `test_legal_api_security.py` | Prevented |
| V20 | Findings carry **reproducible evidence** | `AgentFinding.evidence`, `voucher_snapshot`, `evidence_display` | PG-E2E S1/S3 (evidence + snapshot present); SUITE `test_remediation_presentation.py` (D-17/D-18) | Verified |

## 4. Correction safety (brief §5)

| Control | Evidence | Result |
|---|---|---|
| Only eligible findings produce an **executable** proposal | CODE `proposals.py::auto_preparable` (`finding_class == confirmed_validation_failure`, status NEW, has a voucher, no earlier proposal, not a `SCAN:` finding); scan findings get `executable=False` | Verified (code + suite `test_auto_correction.py`) |
| **No statistical suspicion** triggers a correction | `AUTO_PREPARE_CLASS = "confirmed_validation_failure"`; statistical/suspected classes are excluded; the society can switch auto-prepare off (`auto_prepare_corrections`) | Verified (code + suite) |
| Auto-prepare never executes | PG-E2E S1: proposal `PENDING`, nothing cancelled until a person approves | Verified |
| **Maker–checker** | `assert_maker_checker`: proposer cannot approve an executable proposal; refused with 403 and audited | Verified for **person-made** proposals (suite D-09). **Gap AA-09:** agent-prepared proposals have `created_by = NULL`, so the check returns early; PG-E2E **S6**: admin entered two duplicate vouchers and **approved the agent's cancellation of his own voucher → `EXECUTED`** |
| **Stale** voucher protection | fingerprint compared under a row lock | PG-E2E S2: voucher edited after the proposal → approval refused **409**, proposal `STALE` |
| Double approval | status check | PG-E2E S3: second approval → **409** |
| Cross-society approval | `_get_proposal` scoped by society | PG-E2E S2: **404** |
| **Financial-year lock** | corrections run through `cancel_manual_voucher` / `update_manual_voucher` which call `assert_open` | CODE; SUITE `test_books_integrity.py` for the service. Not separately probed through a proposal against a closed year (see §5) |
| Reversals/cancellations safe | duplicate re-check before cancelling (`_duplicate_still_holds`); a duplicate whose twin was already cancelled is not cancelled | CODE; SUITE `test_auto_correction.py` |
| **Audit trail** | PG-E2E S3: audit rows `proposal_created`, `proposal_approved` (with proposer, approver, time, voucher number), `proposal_verified`; the accounting service's own audit log records the cancellation | Verified |
| **Post-correction verification** | PG-E2E S3: `verification: {finding_cleared: true, remaining_rules: []}`, finding → `RESOLVED` with the proposal as the note | Verified |

## 5. Not executed / unverified

* **Closed-year correction through a proposal** was read in code (the service guards it) but not run end to end.
* **GST and TDS amounts** are exercised by the accounts/vendor suites; the agent has no GST/TDS *detection* rule (e.g. wrong TDS section or rate).
* Developer-advance, amenity and bank-reconciliation postings were not in the run set beyond what the accounts suite touches.
* Flutter behaviour is covered in the current-state audit §7.
