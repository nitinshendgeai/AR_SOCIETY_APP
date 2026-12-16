# Sinking Fund, Major Repairs Fund and Reserve Fund: audit, accounting validation and gap analysis

Audit date: 13 December 2026. Branch `main` at `481985e0`. Audit only: no source, schema, migration, ledger mapping or data was changed.

Implementation status (added later; the findings below are as audited): D1–D5 are addressed in `docs/implementation/PHASE_1_FUND_ACCOUNTING_IMPLEMENTATION.md`.

**How to read the evidence**

- **Run**: reproduced through the API on a throwaway SQLite database built from a copy of `backend/` outside the repository.
- **Read**: established from the code; not executed.
- The Flutter app was read, not run. PostgreSQL behaviour was not tested.

Paths are relative to `backend/app/` unless they start with `backend/`, `mobile/` or `docs/`.

## 1. Executive Summary

**Conclusion: OPTION B.** The application is partially sufficient and needs targeted enhancements and defect fixes. Double-entry books, standard fund ledgers, billing into those ledgers and a Schedule of Funds already exist. No second accounting engine is needed.

| Area | Status |
|---|---|
| Sinking Fund | PARTIALLY IMPLEMENTED |
| Major Repairs Fund | CONFIGURATION ONLY (collection); NOT IMPLEMENTED (projects); Special Levy route ACCOUNTINGALLY INCORRECT |
| Reserve Fund | PARTIALLY IMPLEMENTED; transfer premium treatment ACCOUNTINGALLY INCORRECT |
| Custom funds | CONFIGURATION ONLY, with an income-by-default trap |
| Fund collection (demand, receipt) | PARTIALLY IMPLEMENTED |
| Flat-wise, fund-wise tracking | NOT IMPLEMENTED |
| Fund utilisation | PARTIALLY IMPLEMENTED (entry only; no control) |
| Fund balance | PARTIALLY IMPLEMENTED |
| Fund-wise reporting | PARTIALLY IMPLEMENTED |
| Balance Sheet presentation | FULLY IMPLEMENTED for fund ledgers |

**Fix before relying on the books** (details in section 6):

1. Special Levy money is credited to **income**, not to a fund (Run).
2. A new custom fund is credited to **income** until it is remapped (Run).
3. The same period can be billed twice, doubling fund demands (Run).
4. A fund can be overdrawn and the bank taken negative; only the bank is warned about (Run).
5. A charge head's end date is ignored, so a time-bound contribution keeps billing (Run).

## 2. Existing Architecture

| Layer | Where |
|---|---|
| Chart of accounts | `modules/accounts/services/chart_of_accounts.py`; tables `account_groups`, `accounts`. Group `funds` = "Reserve Fund & Other Funds" (liability) |
| Vouchers and double entry | `modules/accounts/services/accounts_service.py` (`build_voucher`, `_balanced`); tables `vouchers`, `voucher_entries`, `voucher_documents`, `voucher_revisions` |
| Automatic posting | `modules/accounts/services/postings.py` (`AccountPostings.post_bill`, `_post_member_receipt`) |
| Statements and year close | `modules/accounts/services/reports.py`; table `account_year_closings` |
| Billing | `modules/billing/`; tables `maintenance_elements`, `maintenance_charge_configs`, `maintenance_bills`, `invoice_line_items`, `payment_receipts`, `payment_allocations`, `flat_charges`, `maintenance_settings` |
| Special levy | `modules/levy/`; tables `levy_plans`, `levy_exemptions`, `levy_shares` |
| FD register | `modules/fd_register/` (`/fixed-deposits`); tables `fixed_deposits`, `fd_interest` |
| Compliance and resolutions | `modules/accounts_agent/legal/`; table `accounts_agent_resolutions` |
| Governance | `modules/governance/models/governance.py` (meetings, resolutions) |
| Permissions | `core/dependencies.py` (`manager_above`, `admin_committee`, accounts entry); `core/rbac_seed.py`; `assert_society_access` |
| Flutter | `mobile/lib/features/` `accounts`, `maintenance_billing`, `billing`, `levy`, `fd_register`, `accounts_agent`; menu in `mobile/lib/core/navigation/app_menu.dart` |

`voucher_entries` carries `flat_id`, `vendor_id` and `entity_account_id`. It has **no fund or project dimension**: a fund is exactly one ledger account.

The project already records part of this gap in `docs/GAP_ANALYSIS_GLEX_TOOLKIT.md` (fund registers, investment tracker, major repair planning, fund dashboard).

## 3. Existing Fund-related Features

| Feature | Status | What exists | What is missing |
|---|---|---|---|
| Sinking Fund | PARTIAL | Ledger 1102; element and charge head; billing Cr Sinking Fund; schedule and Balance Sheet (Run) | Utilisation control, flat-wise register, investment link |
| Major Repairs Fund | CONFIG ONLY / NOT IMPLEMENTED | Ledger 1104; reachable by element plus ledger review (Run) | No standard element or mapping; no project; no project expenditure |
| Statutory Reserve Fund | PARTIAL | Ledger 1101; `close_year` transfers a chosen share of surplus; Reserve and Contingency elements (Read) | Entrance, transfer and premium receipts not appropriated; 25% not enforced |
| Custom funds | CONFIG ONLY | New ledger under group `funds`; element remapping (Run) | No fund master; wrong default |
| Fund collection | PARTIAL | Cycle billing, receipts, set-off against oldest bills (Run) | Duplicate guard for fixed heads; fund-wise receipt allocation |
| Flat-wise tracking | NOT IMPLEMENTED | Bill lines show per-flat demand; members' dues show total outstanding per flat | Demanded / collected / outstanding **per fund** |
| Fund utilisation | PARTIAL | Payment or Journal voucher debiting the fund; maker-checker; document attachment (Run / Read) | Resolution link, balance check, project |
| Fund balance | PARTIAL | Opening, additions, utilised, closing per ledger (Run) | Collected versus demanded; available balance |
| Fund reporting | PARTIAL | Schedule of Funds, ledger statement, compliance findings | See section 8 |
| Financial statements | FULL (presentation) | Funds under liabilities on the Balance Sheet; demands kept out of Income & Expenditure (Run) | Earmarked investment disclosure |

## 4. Evidence and File References

**Ledgers and mapping**, `modules/accounts/services/chart_of_accounts.py`
- Lines 43–48: `reserve_fund` 1101, `sinking_fund` 1102, `repair_fund` 1103, `major_repair_fund` 1104, `education_fund` 1105, `building_fund` 1106.
- `ELEMENT_LEDGER` (141): maps repair, sinking, reserve, contingency (to Reserve) and education. **Nothing maps to `major_repair_fund` or `building_fund`.**
- `CHARGE_TYPE_LEDGER` (163): `SPECIAL_ASSESSMENT` and `OTHER` go to `other_charges_recovered` (income).
- Line 97: `transfer_premium` 3012 is an income ledger.

**Posting**, `modules/accounts/services/postings.py`
- `post_bill` (163): Dr Members' Dues (flat), Cr one ledger per bill line.
- `_post_member_receipt` (208): Dr cash/bank, Cr Members' Dues or Advance. Receipts are not fund-wise.

**Billing**
- `modules/billing/services/standard_elements.py` 34–59: repair 0.75% and sinking 0.25% default to **% of monthly service charges**; all elements seeded `gst_applicable=True` (line 118).
- `modules/billing/models/billing.py`: `ChargeBasis.CONSTRUCTION_COST_PCT` exists; `effective_from` / `effective_to` (197).
- `modules/billing/services/maintenance_calculator.py` 221: charge query filters `is_active` only.
- `modules/billing/services/billing_service.py`: `_generate_bills` (568) refuses regenerating the same cycle; `_period_overlaps` (528) covers expense-based heads only.
- `modules/billing/services/allocations.py`: sets payments against whole bills.

**Levy**: `modules/levy/services/levy_service.py` `post` (266) raises `flat_charges` with `SPECIAL_ASSESSMENT` (288). `approve` (214) takes a free-text reference. Routes `/levy-plans` require admin or committee.

**Reports and vouchers**
- `reports.py`: `funds` (425), `close_year` (530; accepts 0–100%), `DEFAULT_RESERVE_PCT = 25` (62).
- `accounts_service.py`: `approve_manual_voucher` (602), `_manual_lines` (664; no fund balance, resolution or document check).
- `modules/accounts/routes/accounts.py`: `GET /accounts/chart/{sid}`, `/accounts/ledgers`, `/accounts/vouchers`, `/vouchers/{id}/approve|reject|documents`, `GET /accounts/reports/{sid}/{trial-balance|income-expenditure|balance-sheet|receipts-payments|funds}`.

**Compliance**, `modules/accounts_agent/legal/`
- `compliance.py`: `FUND_KEYS` (47), `chk_fund_rates` (282), `chk_fund_minimum_collection` (339), `chk_fund_utilisation` (903; findings `L-FND-USE-01/02`, `A-FND-INC-01`), `_balance` (959, no approval filter), `chk_fund_balances` (`A-FND-BAL-01`). Detective only; custom ledgers are not monitored.
- `resolutions.py` `authorising` (152): a resolution matches only by vendor, **ledger**, work order or contract.
- `seed.py` 94–117: fund rules, marked unverified.

**FD**: `modules/fd_register/services/fd_service.py` posts no voucher; `purpose` is free text (`models/fd.py` 27).

**Existing tests**: `backend/tests/accounts/` (`test_reports.py`, `test_accounts.py`, `test_books_integrity.py`), `backend/tests/billing/` (`test_maintenance_elements.py`, `test_service_charge_pct.py`, `test_maintenance_calculation.py`), `backend/tests/accounts_agent/` (`test_legal_compliance.py`, `test_ledger_mapping.py`, `test_entry_correctness.py`), `backend/tests/levy/` (does not assert the ledger credited), `backend/tests/fd_register/`, `mobile/test/` (`levy_test.dart`, `fd_register_test.dart`).

## 5. Bye-law Compliance Assessment

**Source**: the Model Bye-laws of Co-operative Housing Society, **2014 edition**, bundled at `modules/accounts_agent/legal/data/model_byelaws_2014.pdf`. These are *model* bye-laws. The society's **registered** bye-laws, later amendments, government directions and Rules made under the Act govern, and were not available to this audit. The repository states that the 2026 Amendment Rules text was never read (`legal/seed.py` header). Confirm each point with the society's auditor.

**Numbering differs from the brief**: clause 12 is the Reserve Fund, clause 13 creates **all** contribution funds (repairs, major repairs, sinking, education), and clause 14 governs **utilisation** of all funds.

| Clause | Requirement in the model text | Application | Assessment |
|---|---|---|---|
| 12(a)(i–iii), 12(b) | Reserve Fund includes all entrance fees, transfer fees and transfer premium, appropriated when finalising accounts | Premium posts to income ledger 3012; transfers post no voucher; close-year moves only a % of surplus | **Gap.** Manual receipt Cr Reserve Fund is possible |
| 12(a)(iv), 147(a) | 25% of net profit to Reserve Fund | Default 25%; any value 0–100 accepted | **Gap**: warn or block below 25% |
| 12(a)(v) | Donations not given for a specific purpose go to Reserve Fund | Manual entry only | Configuration |
| 13(a) | Repairs fund at least 0.75% a year of certified construction cost per flat | Default is 0.75% of service charges | **Change the basis** (configuration). Cost is one society-wide rate per sq ft, not per-flat certification |
| 13(b) | Major repairs fund as the General Body decides, pro rata on area | No standard element | Configure per sq ft |
| 13(c) | Sinking fund at least 0.25% a year of certified construction cost excluding land | Default is 0.25% of service charges, normally far below | **Change the basis** (configuration) |
| 13(d) | Education fund ₹10 per flat per month or as the General Body decides | Element exists | Configure |
| 14(a) | Reserve Fund: repairs, maintenance, renewals | No purpose control | Gap |
| 14(b) | Repairs fund: maintenance, repairs, renewals | No purpose control | Gap |
| 14(c) | Sinking fund: General Body resolution; reconstruction, structural work or heavy repairs on the Architect's opinion or certificate | No resolution, certificate or balance check | **Gap** |
| 14, closing paragraph | **All** funds used only with specific prior General Body approval | Seed rule allows Managing Committee for repair and education funds | **Seed rule looks inconsistent with the model text**; check the registered bye-laws |
| 15 | Invest under s.70; fund collections long term, with the interest earned | FD register not linked to funds or books; interest goes to Income & Expenditure | **Gap**: earmarking and interest appropriation |
| 140(6), 140(8) | Sinking Fund Register; Investment Register | Fund ledger and FD register only; no member-wise sinking register | **Gap** for the Sinking Fund Register; confirm the required format |

**Statutory versus design choice.** The clauses above are requirements to verify. A fund master, project tracking, available-balance blocking and a bank/FD reconciliation report are **recommended ERP design**, not bye-law text. Nothing read requires a separate bank account per fund.

**Tax**: whether GST applies to fund contributions is a question for the society's CA. The app marks fund elements GST-applicable; no tax conclusion is drawn here.

## 6. Accounting Validation

**What is correct (Run)**

- A fund demand posts Dr Members' Dues, Cr the fund. It is not treated as income.
- A receipt moves Members' Dues to Bank; the fund is unchanged.
- Rejecting an online payment restores the dues. Cancelling an unpaid bill reverses the fund credit.
- A Payment or Journal stays out of the books until a second person approves it.
- Trial Balance and Balance Sheet balanced in the scenario.

**Classification of additional collections**

| Collection | Treatment |
|---|---|
| Regular maintenance and service charges | Income |
| Sinking, repairs, major repairs, reserve contributions | Fund (liability side of the Balance Sheet), not income |
| Advance from a member | Liability |
| Refundable deposit | Liability |
| Special levy for a capital or major repair project | Normally the relevant fund, per the General Body resolution; confirm with the auditor |

**Defects**

| # | Finding | Evidence | Severity |
|---|---|---|---|
| D1 | Special Levy credits **Other Charges Recovered** (income). Sinking and Major Repair Fund unchanged | Run: ₹2,00,000 levy | High |
| D2 | A flat or bulk extra charge goes to income even when titled "Sinking Fund" (no element-linked head in the test) | Run | High |
| D3 | A custom fund element is credited to income until remapped | Run: "Painting Fund" | High |
| D4 | A second cycle for the same dates bills fixed heads again | Run: ₹5,00,000 demanded twice | High |
| D5 | `effective_to` is stored but ignored | Run: head ending 2001 was billed | High |
| D6 | Spending beyond the fund balance is accepted. The only warning was negative bank; the fund showed −₹3,00,000 in the schedule | Run | High |
| D7 | Transfer premium is income and nothing appropriates it to the Reserve Fund | Read; bye-law 12 | Medium |
| D8 | A resolution recorded in the app sends no ledger, so the fund-use check cannot match it and reports "no resolution". The API accepts `account_id` | Read | Medium |
| D9 | Compliance fund balance counts unapproved vouchers, unlike the statements | Read | Low |
| D10 | Legacy `payment_receipts` have no reversal route (`is_reversed` is set for vendor payments only) | Read | Low |

### D1 in detail: the `SPECIAL_ASSESSMENT` mapping

**Cause.** `levy_service.py` (`post`, line 288) raises every levy instalment as a flat charge of type `SPECIAL_ASSESSMENT`. `CHARGE_TYPE_LEDGER` in `chart_of_accounts.py` (line 171) maps that type to `other_charges_recovered`, an income ledger. A levy plan carries no fund, so posting has nothing else to choose.

**Entry made when the levy is billed:** Dr Members' Dues (flat-wise), Cr Other Charges Recovered.
**Entry wanted, where the General Body resolved it as a fund contribution:** Dr Members' Dues, Cr the named fund.

**Impact (Run: ₹2,00,000 levy on a two-flat test society).**

| Statement | Effect |
|---|---|
| Trial Balance | **Still balances** (₹2,06,500 each side), so the error is not detected by it. The credit sits under Income from Members instead of Reserve Fund & Other Funds |
| Income & Expenditure | Surplus overstated by ₹2,00,000 |
| Balance Sheet | **Still balances.** ₹2,00,000 appears as surplus for the year instead of under the fund; the fund is understated by the same amount. Members' Dues are correct |
| Schedule of Funds | The levy does not appear |
| Year-end close (Read) | The surplus includes the levy, so the Reserve Fund share is computed on it and the rest is carried in the Income & Expenditure balance |

**Verification with actual bills (Run).** Two flats; Sinking Fund and Reserve Fund heads active; one cycle billed, then a ₹2,00,000 levy approved, posted and billed in a second cycle.

| Bill | Lines | Total |
|---|---|---|
| INV-2026-27-00001, 00002 (before levy) | Sinking 625, Reserve 1,000 | 1,625 each |
| INV-2026-27-00003, 00004 (with levy) | Sinking 625, Reserve 1,000, `special_assessment` 1,00,000 | 1,01,625 each |

Vouchers BV/2026-27/0003 and 0004 (approved, each): Dr Members' Dues 1,01,625; Cr Sinking Fund 625; Cr Reserve Fund 1,000; **Cr Other Charges Recovered 1,00,000**.

| Ledger (₹) | Trial Balance before | Trial Balance after | Balance Sheet before | Balance Sheet after |
|---|---|---|---|---|
| Members' Dues (Dr / asset) | 3,250 | 2,06,500 | 3,250 | 2,06,500 |
| Sinking Fund (Cr / fund) | 1,250 | 2,500 | 1,250 | 2,500 |
| Reserve Fund (Cr / fund) | 2,000 | 4,000 | 2,000 | 4,000 |
| Other Charges Recovered (Cr / income) | 0 | **2,00,000** | not shown | not shown |
| Surplus for the year | not shown | not shown | 0 | **2,00,000** |
| Major Repair Fund | 0 | 0 | 0 | 0 |
| Totals, both sides | 3,250 | 2,06,500 | 3,250 | 2,06,500 |

The increase in Sinking and Reserve is the second cycle's own contributions, not the levy.

**Correction for amounts already posted (Run).** A Journal Dr Other Charges Recovered, Cr the fund, approved by a second person, moved the ₹2,00,000 and brought the income ledger to nil. Make such an entry only on the auditor's advice; for a closed year the debit side differs. Cancelled levy instalments need no correction.

**Tax.** An income classification may also affect the income-tax computation. Refer it to the CA.

**Schedule of Funds reading.** "Additions" means amounts **demanded**, not collected. It overstates cash available by the uncollected amount.

## 7. End-to-End Scenario Results

100 flats × ₹5,000 Sinking Fund; ₹4,00,000 collected; then ₹2,00,000 spent.

| # | Step | Result |
|---|---|---|
| 1 | Fund demand | Pass. One cycle, ₹5,00,000. Regenerating the same cycle refused (409); a second cycle for the same dates accepted (D4) |
| 2 | Flat-wise demand | Pass. 100 bills of ₹5,000 |
| 3 | Receivable posting | Pass. Members' Dues ₹5,00,000 Dr, Sinking Fund ₹5,00,000 Cr, no income |
| 4 | Bank receipts | Pass. 81 payments totalling ₹4,00,000; Bank ₹4,00,000, dues ₹1,00,000 |
| 5 | Flat-wise outstanding | Partial. 21 members owe ₹1,00,000 in total dues; no sinking-only column |
| 6 | Fund balance | Partial. Schedule shows ₹5,00,000 (demanded), not ₹4,00,000 (collected) |
| 7 | Trial Balance and Balance Sheet | Pass. Sinking ₹5,00,000 = Dues ₹1,00,000 + Bank ₹4,00,000 |
| 8 | Fund to bank/FD reconciliation | Not available. An FD voucher posted correctly after approval; no report ties it to the fund. The FD register entry itself was not exercised |
| 9 | Project record | Not available. No project entity |
| 10 | Approved expenditure | Partial. Approval is a second-person voucher approval, not a General Body approval |
| 11 | Available balance check | Fail. Overspend accepted (D6) |
| 12 | General Body approval capture | Fail to enforce. Spend accepted with none |
| 13 | Supporting documents | Partial. Attachable to a voucher; not required |
| 14 | Utilisation without treating collection as income | Pass for a direct fund debit |
| 15 | Project-wise utilisation report | Not available |

The probe spent the ₹2,00,000 from the Sinking Fund to test controls. **That is not a recommendation**: a major repair may draw on the Sinking Fund only if it meets clause 14(c).

### Illustrative journal entries

Amounts follow the scenario. Confirm the policy choices with the auditor and record them.

| Event | Debit | Credit | ₹ |
|---|---|---|---|
| Sinking demand (automatic) | Members' Dues (flat-wise) | Sinking Fund | 5,00,000 |
| Collection (automatic) | Bank | Members' Dues | 4,00,000 |
| Earmarked investment (Payment voucher) | Fixed Deposits | Bank | amount invested |
| Interest received on that FD | Bank or Fixed Deposits | Interest on Fixed Deposits | interest |
| Appropriate that interest to the fund (clause 15) | Appropriation to Sinking Fund (new, shown below surplus) | Sinking Fund | interest |
| Major repairs demand | Members' Dues | Major Repair Fund | 2,00,000 |
| Contractor's bill | Major Repairs Expense | Sundry Creditors (less TDS to TDS Payable) | 2,00,000 |
| Payment | Sundry Creditors | Bank | net amount |
| **Option A (recommended for repair expense)**: transfer fund to meet it | Major Repair Fund | Transfer from Major Repair Fund (new, appropriation section) | 2,00,000 |
| **Option B**: charge directly to the fund, replacing the expense and Option A lines | Major Repair Fund | Bank / Sundry Creditors | 2,00,000 |
| Year-end reserve transfer (automatic) | Income & Expenditure | Reserve Fund | chosen share of surplus, at least 25% |

- **Fund accounting**: the demand builds the fund. It never passes through income.
- **Expenditure recognition**: Option A shows the repair in Income & Expenditure and offsets it from the fund. Option B keeps it out. Option B is what the app supports directly.
- **Reserve transfer**: appropriation of surplus, separate from any spending.
- **Works today for vendor bills (Read, not run)**: record the bill to an expense head, then pass a Journal Dr Major Repair Fund, Cr that expense head. The expense nets to zero in Income & Expenditure, so gross spend is visible only in the ledgers.
- Do not credit an ordinary income ledger when transferring from a fund; the compliance check flags it (`A-FND-INC-01`). Option A needs a distinct appropriation ledger that the check and statements recognise.

**Reconciliation identity** (no separate bank account needed):
Fund balance = earmarked FD and bank + uncollected fund demand + any shortfall in earmarking.
In the scenario after spending ₹2,00,000: fund ₹3,00,000 = liquid ₹2,00,000 + uncollected ₹1,00,000. **Available to spend = demanded − uncollected − utilised.**

## 8. Existing vs Required Functionality

Class: **1** no development, configuration; **2** minor enhancement; **3** new feature; **4** defect to correct.

| Requirement | Existing Status | Existing Implementation | Gap | Recommended Action | Class |
|---|---|---|---|---|---|
| Sinking Fund | Partial | Ledger, element, billing, schedule | Default basis; utilisation; register | Change basis; add controls and register | 1, 3 |
| Major Repairs Fund | Config only | Ledger 1104; element review | No standard element or mapping; no projects | Configure now; add element, mapping, projects | 1, 2, 3 |
| Reserve Fund | Partial | Ledger, year-end transfer | Clause 12 receipts; 25% guard | Post premium and fees to Reserve; guard | 4, 2 |
| Custom Fund Master | Config only | Ledger under `funds` plus review | No master; income by default | Fix default; add fund metadata | 4, 3 |
| Fund-wise Billing | Partial | Elements and charge heads | D2, D4, D5; no one-off fund call | Fix; add fund demand run | 4, 2 |
| Flat-wise Collection | Not implemented | Total dues only | No per-fund collected or outstanding | Line-level allocation and register | 3 |
| Fund Utilisation | Partial | Voucher, approval, documents | No resolution, balance, purpose or project | Utilisation workflow on top of vouchers | 3, 4 |
| Fund Reports | Partial | Schedule of Funds, ledgers | Collection, outstanding, utilisation, project, investment | New reports over existing data | 3 |

## 9. Configuration Guide

Items marked (Run) were confirmed at API level. Screen names come from the Flutter source; the screens were not operated.

**A. Sinking and Repairs funds**
1. **Maintenance Billing → Rules** tab: enter **Construction cost per sq ft (₹)** from the Architect's certificate.
2. **Maintenance Elements**: set Sinking Fund and Repairs & Maintenance Fund to the **% of construction cost (yearly)** basis at the General Body's rates. Use **Update charge heads**.
3. **Maintenance Billing → Charge Heads**: confirm both heads, or add them with **Add Charge Heads from Elements**.

**B. Major Repairs Fund** (Run at API level with a fixed amount per flat; the per sq ft basis was not exercised for this element)

Before starting: General Body resolution fixing the rate (clause 13(b)); every flat's area recorded; an admin or committee login.

1. Menu **Finance & Maintenance → Maintenance Elements → Add Element**.
   - **Name**: exactly `Major Repair Fund` (the name is how the existing ledger is matched).
   - **Default calculation**: `Per sq ft of flat area`; enter the approved monthly rate per sq ft.
   - **Bye-law reference**: the registered clause and resolution number. Save with **Add Element**.
2. Menu **Finance & Maintenance → Maintenance Billing → Charge Heads** tab → **Add from elements** → tick Major Repair Fund → **Add 1 Charge Head**. Do not generate bills yet.
3. Dashboard → **Accounts Agent** → **Bye-law & compliance** → **Element → ledger map**. Tick the Major Repair Fund finding (credited to the wrong kind of ledger), then **Apply 1 selected**. The proposed ledger must read **Major Repair Fund**.
4. **Maintenance Billing → Cycles** → **New Cycle** for a period not already billed → preview → **Generate** → **Issue**.
5. Verify: **Accounts → Schedule of Funds** shows the billed total under Major Repair Fund, and Other Charges Recovered has not moved.
6. To stop collecting: **Charge Heads → Remove Charge Head**.

**C. Custom fund** (Run): as B, with "Fund" in the element name. The review offers to create a new fund ledger. Step 3 is essential; skipping it books the money as income.

**D. One-time contribution**
- Add the fund head to the next regular cycle, then use **Remove Charge Head** afterwards. Do not rely on an end date.
- Do not create a second cycle for a period already billed.
- Do not use **Special Levy** or **Add Fine / Charge** for fund money until D1 and D2 are fixed.

**E. Receipts**: **Online Payments → Record Payment**, choosing the bank ledger. Payments are set against the oldest bills.

**F. Investment**
1. **Accounts → Payment**: debit Fixed Deposits, credit the bank. A second person approves under **Approvals**.
2. **FD Register → Add FD**, with the fund name in the purpose field. The register posts nothing to the books.
3. **Record interest received** records it in the register; post the accounting voucher separately.

**G. Utilisation**
1. **Accounts → Schedule of Funds**: check the balance, then deduct uncollected demand by hand.
2. Pass the General Body resolution and record it in **Governance & resolutions** (add button **Resolution**). It will not yet link to the fund ledger (D8).
3. **Accounts → Payment** debiting the fund ledger. Attach the resolution, Architect's certificate and bills to the voucher.
4. A different admin or committee member approves.

**H. Custom ledger and opening balances**: **Chart of Accounts → Add Ledger** under "Reserve Fund & Other Funds". Enter existing fund balances from the last audited Balance Sheet as opening balances, agreed with the auditor.

**I. Reports**: **Schedule of Funds**, **Balance Sheet**, **Trial Balance**, **Members' Ledger**, **Invoice Register**, **Receipts Register**.

### Sinking and Reserve Funds: no development needed to collect

(Run: construction cost ₹3,000 per sq ft and two 1,000 sq ft flats. Sinking at 0.25% billed ₹625 per flat a month to Sinking Fund; Reserve at ₹1 per sq ft billed ₹1,000 per flat to Reserve Fund; neither touched income.)

| Fund | By configuration | Needs development |
|---|---|---|
| Sinking | Rate, basis, billing, receipts, ledger, schedule, Balance Sheet | Approval and balance control on spending, member-wise Sinking Fund Register, investment link |
| Reserve | Member contributions; year-end share of surplus (enter at least 25%); manual receipts credited to Reserve Fund for entrance and transfer fees | Automatic treatment of transfer premium and fees, 25% guard, utilisation control. Until then, pass an approved Journal for any premium posted to income, on auditor's advice |

### All configuration changes (no code)

1. Enter construction cost per sq ft.
2. Set Sinking and Repairs elements to **% of construction cost (yearly)** at the resolved rates.
3. Add Sinking, Repairs, Reserve and Education charge heads as resolved.
4. Add the Major Repair element and remap it (B above).
5. Create and remap any custom fund.
6. Enter opening fund balances from the audited Balance Sheet.
7. Record investments by voucher and in the FD Register with the fund named.
8. At year close, enter a Reserve share of at least 25%.

## 10. Recommended Development Changes

The list below is **code** only; configuration is in section 9.

**Corrections (class 4)**
1. Levy: each plan names a fund; its bill lines credit that fund (D1).
2. Flat charges: carry an explicit credit ledger; never fall back to income for a fund (D2).
3. A fund element defaults to a fund ledger, or billing stops with a clear message (D3).
4. Refuse or require confirmation for an overlapping period on fixed contribution heads (D4).
5. Honour `effective_from` / `effective_to` (D5). Review existing heads with past end dates first, since behaviour changes.
6. Check available fund balance on submit and approve (D6).
7. Route transfer premium and fees to the Reserve Fund or appropriate them at year end (D7). Historical entries need the auditor's decision; do not rewrite them automatically.
8. Add the ledger field to the resolution form (D8); filter approved vouchers in `_balance` (D9).
9. Align the fund-approval rule with the registered bye-laws, as a new rule version.

**Minor enhancements (class 2)**: standard Major Repair element and `ELEMENT_LEDGER` entry; construction-cost basis as the default once a cost is entered; warning below 25% at year close; "demanded" and "collected" labels on the schedule.

**New features (class 3)**: fund metadata, utilisation and project workflow, flat-wise fund register, investment earmarking, reports (section 11).

## 11. Proposed DB/API Design

Proposal only. It extends the current engine; vouchers remain the single source of balances.

### Tables

| Table / change | Fields |
|---|---|
| `funds` (one row per fund ledger; not a second ledger master) | id, society_id, `account_id` (unique, to `accounts`), code, name, category, purpose, collection_method, contribution_basis, bye_law_ref, effective_from, approval_authority, requires_architect_certificate, utilisation_restrictions, is_active |
| `fund_demands` | id, society_id, fund_id, resolution_id, amount or basis, financial_year, billing_cycle_id, status |
| `fund_projects` | id, society_id, fund_id, name, estimate, approved_amount, resolution_id, status |
| `fund_utilisations` | id, society_id, fund_id, project_id, resolution_id, approved_amount, voucher_id, certificate_document_id, status |
| `invoice_line_items.fund_id` | nullable |
| `payment_line_allocations` | payment allocation, invoice line, amount |
| `flat_charges.credit_ledger_id`, `levy_plans.fund_id` | nullable |
| `fixed_deposits.fund_id` | nullable |

Project actuals are the sum of linked vouchers, never typed. Names and codes stay configurable; the standard funds are seeded rows. Documents reuse `voucher_documents`; resolutions reuse `accounts_agent_resolutions`.

**Policy needed before building**: how a part payment splits across fund and non-fund lines (priority or pro rata). Apply it prospectively and mark historical splits as derived.

**Migrations (later, on approval)**: additive and nullable; backfill `funds` from ledgers in group `funds`; no change to posted vouchers.

### Endpoints

| Endpoint | Purpose | Permission |
|---|---|---|
| `GET/POST/PATCH /accounts/funds` | Fund master | read `manager_above`; write `admin_committee` |
| `POST /accounts/funds/{id}/demands` | Demand through existing billing | `admin_committee` |
| `POST /accounts/funds/{id}/utilisations`, `/approve` | Creates a voucher through `AccountsService` | entry by accounts entry; approval by another committee member |
| `GET/POST /accounts/funds/{id}/projects` | Projects | as above |
| `GET /accounts/reports/{sid}/fund-{summary,contributions,collections,outstanding,utilisation,projects,balances,investments}` | JSON and PDF | `manager_above`, accounts entry |

**Validation**: society match on every id; approved resolution dated on or before the voucher; amount within both approval and available balance; active fund; open financial year; documents present.

**Audit and isolation**: log create, approve, reject and override through the existing audit service; every table carries `society_id`; reuse `assert_society_access`.

**Financial year**: balances derived from voucher dates and year-close records; no separate fund balance store.

## 12. Testing Requirements

**Run in this audit**: temporary probes for the scenario and defects, the Major Repair configuration route, and the levy statement effect with Sinking and Reserve billing. None was added to the repository.

### Existing test results

Final run, 13 December 2026: each folder of `backend/tests/` in its own process on its own scratch copy, SQLite, Python 3.12.16, `requirements-dev.txt`. All five processes finished and none is still running.

| Folder | Tests | Passed | Failed | Skipped | Errors | Exit code |
|---|---|---|---|---|---|---|
| `accounts` | 220 | 220 | 0 | 0 | 0 | 0 |
| `billing` | 472 | 472 | 0 | 0 | 0 | 0 |
| `levy` | 21 | 21 | 0 | 0 | 0 | 0 |
| `fd_register` | 17 | 17 | 0 | 0 | 0 | 0 |
| `accounts_agent` | 437 | 423 | 4 | 10 | 0 | 1 |
| **Total** | **1,167** | **1,153** | **4** | **10** | **0** | |

**Failures** (all in `accounts_agent`, all need PDF text extraction)
- `test_contract_review.py::test_pdf_pages_are_tracked_and_the_marked_up_pdf_is_a_real_pdf_with_the_quotes`
- `test_model_byelaws_fallback.py::test_the_bundled_copy_is_cut_into_all_170_bye_laws_in_order`
- `test_model_byelaws_fallback.py::test_nothing_loaded_loads_the_model_bye_laws_once_and_answers_from_them`
- `test_model_byelaws_fallback.py::test_the_api_answers_a_member_from_the_model_bye_laws`

**Cause**: the audit machine has no `pdftotext` (poppler), which `legal/documents.py` and the contract test call. A rerun of the contract test and the whole fallback file with a temporary `pdfminer`-based stand-in on `PATH` gave 7 passed. This points to the environment, not a code defect; it was not repeated with real poppler. Confirm the production server has poppler installed, because without it the app cannot read uploaded bye-law documents.

**Skipped**: 10 tests in `test_postgres_integration.py` (`AGENT_TEST_PG_URL` not set), so PostgreSQL behaviour is unverified.

An earlier single-process run was stopped before finishing and is not counted.

`flutter test` and `flutter analyze` were not run: no code changed and the app was not exercised.

**Tests to add with the changes**

| Area | Cases |
|---|---|
| Entries | Every fund posting balances; levy and extra charges credit the fund |
| Demand | Duplicate and overlapping period refused; effective dates honoured; cancellation reverses |
| Receipts | Full, partial, reversed; per-fund outstanding and the allocation policy |
| Balances | Opening and closing across year close and reopen |
| Utilisation | Approved, unapproved, wrong authority, over approval, insufficient balance, concurrent approvals |
| Reports | Flat-wise totals equal ledger; TB and Balance Sheet agree; investment reconciliation |
| Security | Another society denied; role matrix; audit rows written |
| Regression | Maintenance billing, receipts, registers and statements unchanged |

## 12A. What is verified and what is not

**Verified by running (API level, SQLite, scratch copy)**
- Fund demand, flat-wise bills, receipts, dues, Trial Balance and Balance Sheet for the 100-flat scenario.
- Sinking (construction-cost basis) and Reserve (per sq ft) billing to their fund ledgers.
- Major Repair Fund and a custom fund reaching their ledgers after the element review.
- Payment rejection and unpaid bill cancellation reversing correctly; second-person approval; another society and a resident denied the funds report.
- Levy bills, vouchers and statement impact; the correcting Journal.

**Configuration-only behaviour (works, but only if set up correctly)**
- Construction-cost basis for Sinking and Repairs.
- Major Repair and custom funds: element plus **Element → ledger map**; skipping the second step books income.
- Reserve share at year close; manual receipts to Reserve Fund; opening balances; investment vouchers.

**Code defects, reproduced by running**: D1, D2, D3, D4, D5, D6.

**Code defects or gaps, from reading only (not reproduced)**: D7, D8, D9, D10, reserve share accepted below 25%, fund-approval rule differing from the model text.

**Untested**
- Every Flutter screen and the navigation steps in section 9 (labels read from source).
- PostgreSQL (10 tests skipped), migrations and any real society data.
- Year-end close with funds; partial-payment split across fund lines; concurrent approvals.
- FD register entry and interest; vendor-bill-then-Journal utilisation route; per sq ft basis on the Major Repair element.
- Role permissions beyond the cases listed; audit-log contents for fund actions.
- Backend test folders other than the five in section 12.

## 13. Implementation Priority

| Order | Work | Why |
|---|---|---|
| 0 | Configuration in section 9; review existing postings in Other Charges Recovered and Transfer Premium with the auditor | No code |
| 1 | D1–D5 | Stops wrong books |
| 2 | D6, D8, resolution and document requirement on utilisation | Control |
| 3 | D7, D9, rate and approval defaults, Major Repair element | Compliance |
| 4 | Fund metadata, line-level allocation, flat-wise and Sinking Fund registers | Visibility |
| 5 | Projects, investment earmarking, interest appropriation, remaining reports | Completeness |

## 14. Risks and Accounting Considerations

- Fund money already booked as income overstates surplus and may have affected the year-end reserve transfer and tax. Correct by journal entries the auditor approves; do not edit closed years.
- Sinking and repair contributions on the service-charge basis are likely below the model minimum.
- The Schedule of Funds includes uncollected demand; do not treat it as cash available.
- Direct debits to a fund keep expenditure out of Income & Expenditure. Choose and document one policy.
- Fund investments and their interest are not traceable to a fund.
- Splitting historical receipts by fund involves an assumption; disclose it.
- Honouring end dates and blocking overlaps changes current billing behaviour; announce it.
- Legal rules in the app are unverified, and this audit read only the 2014 model text.

## 15. Final Recommendation

**OPTION B: the application is partially sufficient and requires targeted enhancements.**

Use now, with the steps in section 9: Sinking, Repairs, Reserve and Education contributions through maintenance billing; receipts and member dues; the Schedule of Funds, Trial Balance and Balance Sheet; maker-checker vouchers with attachments. Major Repairs and custom funds need the ledger review before billing.

Do not rely on the application yet for: Special Levy accounting, enforcing approval or balance on fund spending, fund-wise flat collection, project expenditure, or fund-to-investment reconciliation.

No changes will be implemented until approved.
