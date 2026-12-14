# Automatic posting — design for payroll, share capital and fixed deposits (levy and parking fines already post)

**Status:** DESIGN ONLY. Nothing here is implemented, and no existing posting code or the accounting engine is changed by this document.
**Asked by:** audit finding AA-10 ("auto-posting should be there"). **Needs your approval before any code.**

## 1. A correction to audit finding AA-10

The audit said payroll, levy, share capital, FD register and parking fines are not posted automatically. Reading the code again for this design:

| Flow | What actually happens today | So |
|---|---|---|
| **Levy** | `LevyService.post` raises each flat's instalments as `FlatCharge` rows of type `SPECIAL_ASSESSMENT`; they go on the flat's maintenance bill; `AccountPostings.post_bill` posts the bill (Dr Members' Dues, Cr **Other Charges Recovered** `3011`). | **Already posted, via the bill.** Open question: should a levy be income, or credited to a fund/liability instead (§4.4)? |
| **Parking fines** | `ParkingService.bill_fine` raises a `FlatCharge` (`source_type='parking_violation'`) that goes on the next bill and posts with it. Parking *rent* posts to `Parking Charges` `3007` through the bill. | **Already posted, via the bill.** Nothing to build. |
| **Payroll** | `PayrollRunService.finalize` / `pay` only change payslip status and dates. No voucher. | **Not posted.** |
| **Share capital** | `ShareService.issue` / `cancel` / `transfer` only keep the certificate register. No voucher. | **Not posted.** |
| **FD register** | `FdService` creates, adds interest (with TDS), renews, closes. No voucher. | **Not posted.** |

So the gap is **three** flows, not five. Depreciation stays manual (no asset register exists to drive it).

## 2. How a flow posts today (the pattern to follow, unchanged)

`AccountPostings.run(hook, obj, user)` runs a hook in a savepoint so a posting failure never fails the operational action; the voucher
carries `source_type` + `source_id`, so a second call finds `active_voucher(...)` and does nothing (idempotent); a cancel/reverse hook
cancels by source; failures are stored (`AccountingPostingErrorService`) and shown as "pending documents" with `sync_society` to retry.
The Accounts Agent already audits any voucher with a `source_type` through the `R-SRC-*` rules. **No change to `AccountsService` or to
`build_voucher` is proposed**; the new hooks only call them, as `post_vendor_invoice` does.

## 3. Proposed postings

All amounts use existing ledgers unless marked **NEW**. Every voucher gets `source_type` / `source_id` as in the right-hand column.

### 3.1 Payroll (`source_type='payroll_run'`, one voucher per run; payments per payslip)
1. **On `finalize`** — accrue the month's cost:
   - Dr **Salaries & Wages** (4001) = Σ gross; Dr **Employer PF / ESI contribution** = Σ pf_employer + esi_employer (**NEW** expense ledger "Staff PF & ESI (employer)").
   - Cr **Salary Payable** (**NEW**) = Σ net; Cr **PF Payable** (**NEW**) = Σ pf_employee + pf_employer; Cr **ESI Payable** (**NEW**) = Σ esi_employee + esi_employer; Cr **TDS Payable** (1404) = Σ tds; Cr **Advances to Vendors & Staff** (2206) = Σ advance_recovery; Cr other deductions to a payable (**NEW** or reuse).
2. **On `pay`** — per payment batch: Dr **Salary Payable**, Cr Cash/Bank (by `pay_mode`), `source_type='payroll_payment'`, `source_id` = a hash of the payslip ids paid.
3. **Statutory remittance** (PF/ESI/TDS paid to the authority) stays a normal manual payment against the payable ledger; the Accounts Agent gains a finding when a payable stays unpaid past the due date (Phase 4.4).
4. **Reversal:** un-finalising / recomputing a run cancels its voucher by source, exactly as `cancel_bill` does.

*Why accrue on finalize, not on pay:* the cost belongs to the month worked, and the payable is what the books should show between finalising and paying.

### 3.2 Share capital (`source_type='share_certificate'`)
- **On `issue`** — Dr Cash/Bank (the receipt of the share money), Cr **Share Capital** (1001) = `share_count × face_value`.
  The system does not record *how* the member paid the share money, so the voucher needs that detail (mode, date, reference) captured at issue: this is a form change, not just a hook.
- **On `cancel`** — Dr Share Capital, Cr Cash/Bank (refund) only when a refund is recorded; otherwise no entry (a cancelled certificate with no refund is a transfer-out, see below).
- **On `transfer`** — no entry: shares move between members, the capital is unchanged. (Transfer fee, if any, is billed separately by the transfers module.)

### 3.3 Fixed deposits (`source_type='fd'`, `'fd_interest'`, `'fd_close'`)
- **On create** — Dr **Fixed Deposits with Banks** (2101), Cr Bank = principal (the FD ledger already has a per-FD `account_id` hook in the model).
- **On `add_interest`** — Dr Bank = amount − tds, Dr **TDS Receivable** (2205) = tds, Cr **Interest on Fixed Deposits** (3101) = amount. For cumulative FDs where interest is only accrued: Dr **Interest Accrued** (2204), Cr Interest on FDs; settled on close.
- **On `close`** — Dr Bank = `amount_received`, Cr Fixed Deposits = principal, Cr/Dr Interest Accrued / Interest on FDs for the difference.
- **On `renew`** — close the old FD and create the new one in one transaction (two vouchers, same date).
- **On `cancel` / `remove_interest`** — cancel the matching voucher by source.

### 3.4 Levy (decision, not code)
Today a levy raised for a specific purpose (e.g. a repair fund top-up) lands in **Other Charges Recovered** (income). If the society's
practice is to treat a levy as a **fund contribution**, the bill-line ledger for `SPECIAL_ASSESSMENT` should credit the relevant fund
(Sinking/Repair/Major Repair) instead. That is a one-line mapping in `chart_of_accounts.py` plus a per-levy choice of fund. **I will not
change it until you say which treatment your society uses.**

## 4. What the Accounts Agent gets (Phase 4.4)
- The new vouchers carry a `source_type`, so the existing `R-SRC-*` and balance rules apply to them automatically.
- Add "not yet posted" reconciliation findings: an issued certificate, a paid payslip, or an FD with no voucher (reads the source tables, writes nothing). This is how a failed posting becomes visible rather than silent.
- A payable (salary / PF / ESI / TDS) still open past its due date.

## 5. Tests that must pass before merge (each flow)
- Posts once and only once (call the hook twice → one voucher); cancel / reverse removes its effect; closed-year posting is refused cleanly and shows in "pending documents".
- Debits equal credits; ledger totals equal the register (payroll net + deductions = gross; Σ share capital = certificates in force × face value; FD ledger = open principal).
- Society isolation; a posting failure never fails the payroll / share / FD action; `sync_society` retries it.
- A real backfill plan: **do not post history automatically**. An admin-run, dry-run-first "post existing records from <date>" action, using the existing `sync_society(dry_run=True)` pattern.

## 6. Risks
- **Double counting history:** payroll, shares and FDs may already be in the books as manual vouchers. Posting them again would double the figures. Hence no automatic backfill, and an opening-date setting per flow (posts only records on or after it).
- **Statutory accuracy:** PF/ESI/TDS treatment must be confirmed by the society's accountant; the ledgers above are a proposal, not tax advice.
- **New ledgers** change the chart of accounts for every society (additive only; existing ledgers untouched).

## 7. Decisions I need from you
1. **Payroll:** accrue on finalise (recommended) or post only when paid?
2. **Which flows first?** My suggestion: **FD register** (simplest, no new ledgers), then **share capital** (needs the "how was it paid" form fields), then **payroll** (most ledgers, most risk).
3. **Levy:** income (today) or fund contribution? Which fund?
4. **History:** post from a start date you choose, or only new records from go-live?
5. Does your accountant want separate ledgers for employer PF/ESI, or one "Staff statutory contributions" ledger?

*Nothing will be built until you answer and approve a flow. Each flow would be its own branch and pull request.*
