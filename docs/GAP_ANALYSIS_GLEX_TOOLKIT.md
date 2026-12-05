# Gap analysis: Glex Media "Housing Society Toolkit" vs AR Society App

Source of the benchmark: 23 phone screenshots of housing.glexmedia.in (₹299 toolkit, 25 modules x 12 tools, about 300 tools).
Screenshots show Modules 1-20 and 23-25 in full. Module 21 (Credit Cooperative Deposits & Interest) shows the title only, and Module 22 (Operations) shows a cut-off heading. Neither can be compared.

How the app side was checked: backend routes, models and services, the DB map, and mobile screen names. Nothing was run, so "Have" means the code exists, not that it works well.

**Status:** ✅ Have | 🟡 Partial | ❌ Missing | ➖ Not applicable or not visible
**Priority:** P1 = statutory / legal / core money flow, build first. P2 = clear value, next. P3 = polish or verify. P4 = skip or optional.

## 1. Module-level summary

| # | Toolkit module | Status | Priority | Gap in one line |
|---|---|---|---|---|
| 1 | Command Center Dashboard | ✅ | P3 | Dashboard module exists; verify defaulter top-10 and one-click monthly report |
| 2 | Member Register & Share Ledger | 🟡 | **P1** | Member/KYC present; share capital, share certificates, nominee, admission, ceasing registers missing |
| 3 | Flat/Unit & Ownership Records | 🟡 | P2 | Flats, wings, owners, tenants, possession present; carpet/built-up split, co-owner, allotment, doc index missing |
| 4 | Registration, Bye-laws & Governing Docs | 🟡 | P2 | Legal library and rule versions present; registration sheet, registrar log, formation checklist missing |
| 5 | Managing Committee & Office Bearers | 🟡 | P2 | Committee and members present; tenure, signatory, co-option, handover, performance missing |
| 6 | Meetings & AGM Manager | 🟡 | **P1** | Meetings, agenda, minutes, attendees, resolutions present; quorum, notice generator, proxy, dispatch tracker missing |
| 7 | Elections & Voting Tracker | ❌ | P2 | Only generic polls exist; whole election workflow missing |
| 8 | Maintenance Billing & Collection | ✅ | P3 | Very strong; bill-distribution tracker is the only visible gap |
| 9 | Member Dues, Arrears & Interest | 🟡 | P2 | Defaulters, interest, recovery present; final notice, payment plan, dispute/hold, trend chart missing |
| 10 | Sinking, Reserve & Repair Fund | 🟡 | P2 | Funds exist as ledger heads with compliance checks; dedicated fund registers and planning missing |
| 11 | Society Accounts & Cash Book | ✅ | P2 | Cash/bank book, vouchers, ledgers, reconciliation, petty cash present; cheque register and FD register missing |
| 12 | Receipts & Payments, Income & Expenditure | ✅ | P3 | Financial statements and reports exist; verify schedules, year-on-year and audit pack |
| 13 | Budget & Expense Control | 🟡 | P2 | Budget and approvals present; quarterly review, revision, cost-saving tracker missing |
| 14 | Vendor, Contract & AMC | ✅ | P3 | Stronger than toolkit (work orders, TDS, quotations); vendor rating missing |
| 15 | Staff & Payroll | 🟡 | **P1** | Roster, attendance, leave present; payroll is "readiness layer only, no calculations yet" |
| 16 | Complaints & Helpdesk | 🟡 | P2 | Register, assign, status present; feedback, recurring-issue analysis, trend chart, escalation tracker missing |
| 17 | Major Repairs, Structural Audit & Redevelopment | ❌ | **P1** | Work orders cover part of repairs; structural audit, special levy, redevelopment suite missing |
| 18 | Transfer, NOC & Share Certificate | 🟡 | **P1** | Ownership transfer sheet and premium check present; application, fee calculator, NOC, heir, approval log missing |
| 19 | Tenant, Parking & Facilities | ✅ | P3 | Tenant (police verification, agreement), parking, amenity booking, visitors present; move-in/out checklist thin |
| 20 | Statutory Audit & Registrar Compliance | 🟡 | P2 | Compliance calendar and scan present; auditor appointment, audit query, penalty tracker missing |
| 21 | Credit Cooperative Deposits & Interest | ➖ | P4 | Not visible; out of scope for a housing-society app |
| 22 | Operations | ➖ | P3 | Not visible; app has gate, visitor, inventory, assets, lights, gym which may overlap |
| 23 | Notices, Circulars & Communication | 🟡 | P2 | Notices, announcements, emergency alerts, comm log present; template pack missing |
| 24 | Insurance, Legal & Dispute Tracker | ❌ | P2 | Legal library is rule-based, not case-based; insurance and case registers missing |
| 25 | Setup, Guides & Bonus Library | 🟡 | P3 | Onboarding and setup flows exist; ebooks, 90-day plan, FAQ are content, not features |

Count (23 comparable modules): ✅ 5, 🟡 14, ❌ 3, ➖ 1 (Module 21) plus Module 22 unverified.

## 2. Tool-level gaps (only items that are Partial or Missing)

### Module 2 - Member Register & Share Ledger (P1)
- ❌ Share Capital Ledger, Share Certificate Register, Share certificate numbering. Resident and Flat models have no share number, share count or certificate fields.
- ❌ Nominee Register (no nominee table).
- ❌ Member Admission Tracker, Member Ceasing/Resignation Register, Membership/Entrance Fee Tracker.
- ❌ Associate and Joint Member Register.
- 🟡 Member Profile Card, KYC tracker: `kyc_verified`, `id_proof`, `kyc_doc_url` exist on resident and tenant.
- ✅ Member Master, Member Search, Member Dashboard (`resident_master` has 13 screens).

### Module 3 - Flat/Unit & Ownership (P2)
- 🟡 Area register: only `area_sqft`; no carpet vs built-up split.
- 🟡 Ownership History: an `ownership_transfer_sheet` exists in mobile; confirm it keeps a history table.
- ❌ Co-Owner/Joint Holder Sheet, Allotment Letter Tracker, Unit-wise Document Folder Index.
- ✅ Unit master, wing/floor layout, owner vs tenant, possession date, agreement tracker, vacant status.

### Module 4 - Registration & Bye-laws (P2)
- ✅ Governing Document Index, Bye-law reference, Society Rules, Document Expiry (legal library: documents, clauses, hierarchy, rules, versions, reviews).
- 🟡 Bye-law Amendment Tracker (rule versions exist, not an amendment register).
- ❌ Registration Details Sheet, Registration Certificate Tracker, Registrar Correspondence Log, New Society Formation Checklist.

### Module 5 - Managing Committee (P2)
- ✅ Committee Member Register, Office Bearer roles (committee screen and API).
- 🟡 Committee Decision Log (meeting resolutions and `resolutions` in accounts_agent).
- ❌ Term/Tenure Tracker, Responsibility Sheet, Committee Attendance, Sub-committee Planner, Resignation/Co-option Tracker, Authority & Signatory Register, Performance Sheet, new-committee Handover Checklist.

### Module 6 - Meetings & AGM (P1)
- ✅ Meeting list with type, date, venue, agenda, minutes, attendees, resolutions, minutes publishing.
- ❌ Quorum Calculator, Proxy & Voting Record, Notice Dispatch Tracker, Action Item Tracker.
- ❌ Notice Generator for Meeting/AGM/SGM (the agent has a dues-notice drafter, not a meeting notice).
- 🟡 AGM Annual Checklist: AGM is one item in the statutory calendar only.
- 🟡 Meeting Calendar: list view only.

### Module 7 - Elections (P2)
- 🟡 Polls with options and votes (flat-based) can serve as a simple vote.
- ❌ Election schedule, voter list generator, nomination tracker, candidate register, election notice, polling-day checklist, vote count, result declaration, officer tracker, dispute log, expense tracker.

### Module 8 - Billing (P3)
- ✅ Charge master, auto bill generator, bill PDF and ZIP, rate calculator/estimate, parking charges, collection and receipts, receipt PDF, payment modes, advance tracker, monthly summary.
- ❌ Bill Distribution Tracker (issue-all exists; no delivery/read tracking).

### Module 9 - Dues, Arrears & Interest (P2)
- ✅ Outstanding ledger, defaulters with remind, interest and penalty rules, interest waivers, recovery checklist.
- 🟡 Arrears aging, Collection Efficiency %, Dues Dashboard: verify.
- ❌ Final Notice Template, Payment Plan Tracker, Dispute & Hold Tracker, Dues Trend Chart.

### Module 10 - Funds (P2)
- 🟡 Sinking, repair and reserve funds exist as chart-of-accounts heads with rate, minimum-collection and utilisation checks.
- ❌ Corpus Fund Tracker, Fund Transfer Register, Investment of Funds Tracker, Fund-wise Interest Tracker, Major-Repairs Fund Planning, Fund Dashboard.

### Module 11 - Accounts (P2)
- ✅ Cash book, bank book, day book, vouchers, ledgers, trial balance and reports, bank reconciliation (very strong), petty cash, monthly summary.
- ❌ Cheque Issue Register, Fixed Deposit Register (registers hub has rental, receipts, attendance, petty cash and expenses only).

### Module 12 - Financial Statements (P3)
- ✅ Financial statements screens, depreciation, year closing.
- 🟡 Verify: Schedule of Income/Expenses, Year-on-Year Comparison, Surplus/Deficit, Audit-Ready Pack, Annual Report Summary.

### Module 13 - Budget (P2)
- ✅ Annual budget, budget suggestions, overspend check, voucher approvals, recurring expenses, vendor spend and TDS register.
- ❌ Quarterly Budget Review, Budget Revision Tracker, Cost-Saving Tracker, Expense Trend Chart, Committee Sanction Register (work-order sanction exists for vendors only).

### Module 14 - Vendor, Contract & AMC (P3)
- ✅ Vendor master, contracts, AMC schedules and expiry alerts, quotation comparison, work orders, vendor payments, TDS, asset warranty and AMC.
- ❌ Vendor Performance Rating (visit logs exist, no rating).

### Module 15 - Staff & Payroll (P1)
- ✅ Staff master, rosters, geo attendance, leave and balances, duty allocation and checklists, handover, designations.
- 🟡 Salary structure holds PF 12% and ESI 0.75%, but `PayrollService` is "readiness layer only. No calculations yet."
- ❌ Salary Calculator, Salary Payment Register, Advance & Deduction Tracker, PF/ESI Applicability Checker, Staff Performance Notes.

### Module 16 - Complaints (P2)
- ✅ Register, assign, status, reopen, comments, attachments, open counts, department assignment, daily rounds (manager checklist).
- ❌ Member Feedback Sheet, Recurring Issue Analysis, Escalation Tracker, Complaint Trend Chart, Resolution Time/SLA report, Priority sheet (verify priority field).

### Module 17 - Major Repairs & Redevelopment (P1)
- 🟡 Work orders with quotations and sanction act as estimate comparison and contractor selection; repair payments are compliance-checked.
- ❌ Major Repair Planner, Structural Audit Tracker, Repair Progress Tracker, Repair Fund Requirement Calculator, Special Levy Calculator.
- ❌ Redevelopment suite: proposal, developer comparison, member consent, timeline.

### Module 18 - Transfer, NOC & Share Certificate (P1)
- ✅ Ownership transfer sheet (mobile); transfer-premium cap check; certificates module for member certificate requests.
- ❌ Transfer Application Tracker, Transfer Fee & Premium Calculator, NOC Request Tracker and Issue Register, Dues Clearance Certificate, Share Certificate Transfer, New Member Admission Checklist, Sale Agreement Checklist, Timeline Tracker, Committee Approval Log, Heir/Legal Heir Tracker.

### Module 19 - Tenant, Parking & Facilities (P3)
- ✅ Tenant register with police verification and agreement dates, vehicles, parking allocation, amenity booking, usage logs, visitor logs, move-in/out dates.
- 🟡 Tenant Charge Calculator (flat charges exist), Move-In/Out Checklist.

### Module 20 - Statutory Compliance (P2)
- ✅ Compliance calendar (financial statements, audit, AGM, rectification, ITR, TDS, GST), compliance overview and scan, budget and legal checks.
- ❌ Auditor Appointment Tracker, Audit Query Response Tracker, Audit Report Tracker, Registrar Return Tracker, Notice & Penalty Tracker, Statutory Registers Checklist, Compliance Risk Checklist.

### Module 23 - Notices & Communication (P2)
- ✅ Notices with acknowledgement, announcements, emergency/SOS alerts, communication logs, push.
- ❌ Ready-made template packs: circulars, WhatsApp Hinglish, festival/event, water/power shutdown, rule reminders, meeting invitations, polite warnings, welcome letter, newsletter.

### Module 24 - Insurance, Legal & Disputes (P2)
- 🟡 Legal library (rules, sources) and recovery module; asset AMC and warranty alerts.
- ❌ Society Insurance Register, Renewal Alert, Claim Tracker, Legal Case Register, Court Hearing Calendar, Advocate Fee Tracker, Member Dispute Register, Dispute Resolution Log, Builder Dispute Tracker, Legal Notice Tracker.

### Module 25 - Setup, Guides & Bonus (P3)
- ✅ Onboarding module, society setup service, in-app help pages.
- ❌ Sample datasets, ebooks, 90-day committee plan, FAQ, bonus templates. These are content, not code.

## 3. Priority roadmap

| Priority | Items | Why |
|---|---|---|
| **P1** | Share ledger, share certificates and nominee register (M2); Transfer/NOC workflow with fee calculator (M18); AGM notice generator, quorum and proxy (M6); Payroll calculation (M15); Structural audit tracker and special levy calculator (M17) | Statutory registers and notices, the most common real-world requests, and an unfinished core feature |
| **P2** | Elections (M7); fund registers (M10); cheque and FD registers (M11); insurance and legal case registers (M24); notice template pack (M23); dues final notice, payment plan, dispute/hold (M9); audit and registrar trackers (M20); committee tenure and signatory registers (M5); redevelopment suite (M17); complaint analytics (M16); budget review (M13) | Real value, usually extends existing modules |
| **P3** | Verify statements (M12) and dashboard (M1); bill distribution (M8); vendor rating (M14); move-in/out checklist (M19); Module 22; setup content (M25) | Polish or verification |
| **P4** | Credit cooperative module (M21) | Different customer segment |

## 4. Where the app is already ahead of the toolkit
The toolkit is a spreadsheet pack. The app adds real user roles, bank reconciliation with auto-match, voucher approvals, a TDS register, an AI accounts agent with legal compliance scans, geo-fenced attendance, visitor and gate management, parking allocation, amenity booking, emergency/SOS alerts, assets with AMC and warranty, inventory, a gym module and a lights check.

## 5. Caveats
- Modules 21 and 22 could not be compared.
- "Verify" items need a screen-level check.
- Several Partial and Missing calls come from absence of routes, models and screen names. A feature may exist under a different name or only as a report.
