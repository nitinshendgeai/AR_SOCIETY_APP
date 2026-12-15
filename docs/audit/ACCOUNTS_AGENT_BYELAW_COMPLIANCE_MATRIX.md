# Accounts Agent — Bye-law Compliance Matrix

**Audit date:** 14 Dec 2026 · **Code audited:** `main` (see the current-state audit for the commit) · **Status:** audit only, nothing implemented.

## 0. The adopted bye-laws were NOT available to this audit

The brief says to use **the society's actual adopted bye-laws** as the primary reference, to record the exact clause number and
**actual adopted wording**, and **not to substitute the model bye-laws**.

- No copy of the society's adopted / registered bye-laws exists in the repository, in the uploads available to this session, or in
  the test databases. The only bye-law text in the project is the **2014 Model Bye-laws** PDF
  (`backend/app/modules/accounts_agent/legal/data/model_byelaws_2014.pdf`). It is a *model*, it is what the app falls back to when
  a society has loaded nothing, and it was **not used** to fill any "adopted wording" cell below.
- No production database was read (a standing restriction for this work), so I could not check whether a society has already
  uploaded its adopted copy through the Legal Library.
- Therefore every **"Adopted wording"** cell says `NOT AVAILABLE`. The clause numbers and topics in column 2 are **the ones you gave
  in the brief**; I have not confirmed that those numbers, or those titles, match the adopted document.
- Nothing here is a statement of what the bye-laws require. Where a clause needs legal interpretation it is flagged
  **PV** (professional verification needed).

**What is needed to complete this matrix:** the society's registered bye-laws (PDF) uploaded through *Legal Library → Upload* as
`REGISTERED_BYELAWS`, then verified by an authorised person (the app keeps uploaded documents **unverified** until a person verifies
them). The clause extractor (`legal/documents.py::extract_clauses`) will then give exact clause numbers and page references, and
the "Adopted wording" column can be filled from it. A re-run of this matrix against that document is **recommended before any
bye-law rule is built** (roadmap phase 0).

## 1. How the agent treats bye-laws today (what the code does)

| Fact | Evidence |
|---|---|
| Society-specific bye-laws are read from uploaded `LegalDocument`s (`REGISTERED_BYELAWS`, `BYELAW_AMENDMENT`), clause by clause with page numbers, and a document stays **unverified** until a person verifies it. | `legal/documents.py::upload/extract_clauses`, `legal/models.py::LegalDocument` |
| With no society bye-laws loaded the **model bye-laws** are loaded once as a shared, `UNVERIFIED` reference and every answer says so. | `legal/model_byelaws.py`, `assist/bylaws.py::ask` (test `test_model_byelaws_fallback.py`) |
| Compliance rules live in a **versioned rule registry**. Every seeded rule is `UNVERIFIED`/`PENDING_VERIFICATION` (0 verified at seed time) and "model" rules are labelled `MODEL_REFERENCE`. A finding can be at most **POTENTIAL** while its rule is unverified; nothing is shown as a confirmed legal violation. | `legal/seed.py::RULE_PACK`, `legal/registry.py` (tests `test_legal_registry.py`, `test_remediation_legal_approval.py`) |
| Rule figures are cited with the **model** clause numbers. The code itself records that its "bye-law 157" repair limit is clause 156(a) (2014 model, PDF p.49) or 158(a) (49-page edition, p.42) in the model editions that were read. | `legal/seed.py` lines 315 and 447–448 |
| If no bye-laws are loaded the scan raises `L-SRC-BYL-01` (missing documentation). | `legal/compliance.py::chk_legal_sources` (observed in every scan of probes P01–P06, which ran with no bye-laws loaded) |

**Consequence:** no agent rule is bound to a clause *number of the adopted document*. Rules are bound to model/statutory topics.
That is the correct, cautious behaviour while the adopted copy is unloaded, but it means that for clauses 141–160 the matrix below
is mostly "no rule".

## 2. Clause-to-rule matrix (clauses named in the brief)

Legend — **Adopted wording:** always `NOT AVAILABLE` (see §0). **Status:** the capability classification used in the audit:
*IV* implemented and verified · *INV* implemented, not verified · *PI* partially implemented · *NI* not implemented · *NA* not applicable.
**Verification** is the source-verification status of the rule/clause, not of the code.

| Clause (as given) | Topic (as given) | Module | Existing agent rule | Status | Source verification | Test coverage (executed) | Missing functionality | False-positive / false-negative risk |
|---|---|---|---|---|---|---|---|---|
| 141 | Books and registers | accounts (registers, books), agent: none | none | **NI** (agent). The *registers themselves* exist in `accounts` | n/a — no rule | accounts suite: `test_registers`, `test_more_registers`, `test_register_scope`, `test_books_integrity` | No check that the statutory books/registers listed in the adopted clause exist, are up to date or are signed off. | FN: any missing register is invisible to the agent. No FP. **PV**: which books/registers the clause requires. |
| 142 | Separate files and records | documents / governance modules | none | **NI** | n/a | none (agent) | No check that separate files (e.g. per member, per contract) are maintained. | FN. **PV**. |
| 143 | Responsibility for maintaining records | RBAC (`require_admin_committee`), `docs/RBAC_MATRIX.md` | none (RBAC is an access control, not a compliance rule) | **NI** (agent); roles exist | n/a | `tests/rbac`, `tests/security` (suite-level) | No mapping of "who is responsible for which record" to alerts/escalation. | FN. |
| 144 | Petty cash limit | accounts `petty_cash.py` | **Not an agent rule.** The accounts module enforces a society-configured per-expense limit (`petty_cash_settings.expense_limit`). The agent only drafts "petty cash top-up" entries (`accounting_skill`). | **PI** (enforced in accounts; limit is a free setting, **not read from the bye-law**; agent never checks it) | n/a — the figure is the society's own setting, unverified against the clause | `tests/accounts/test_petty_cash.py` (executed in this audit's accounts run); `accounting_skill` tests | The limit is not tied to the adopted clause's figure; no finding if the limit is unset or higher than the clause allows; no check on the float size. | FN if the configured limit exceeds the bye-law limit. **PV** for the figure. |
| 145 | Payment method and cheque threshold | accounts, vendor | **none** | **NI** | n/a | Probe **P01** (executed): a ₹1,50,000 payment out of *Cash in Hand* raised only `R-AMT-LIM-01` (a generic "large expense in a young society" advisory), **no** cash/cheque-threshold finding | No threshold setting, no check that payments above the clause's threshold were made by cheque/bank, no check on payee-account cheques. | **FN (confirmed by probe)**. A future rule must be society-configured from the verified clause (FP risk: petty/cash-allowed categories). **PV**. |
| 146 | Annual account finalisation and returns | accounts (year-end closing), calendar | `L-AUD-01` (statutory audit), `L-CAL-01` (calendar items: audit report, AGM, returns) — dates are labelled *commonly cited … verify* and `chk_calendar` ignores years that ended before the society's registration (D-05 fix) | **PI** | Calendar due dates are **unverified** templates (`legal/calendar.py::_templates`); rule `L-AUD-01` unverified | `test_legal_compliance.py`, `test_remediation_detection.py` (D-05); accounts `test_books_integrity`, `test_reports` (year close). Observed in probes P01–P06: `L-AUD-01`, `L-CAL-01` raised on every scan of a society with no audit record | No check that accounts were finalised/closed on time, nor that the returns the clause lists were filed. Deadlines not verified against the adopted clause. | FP risk for young societies (mitigated by D-05); FN for late finalisation (no year-close timing check). **PV** for deadlines. |
| 147 | Employee security | staff / payroll | none | **NI** | n/a | none | No check of fidelity security / deposit held for employees who handle money, and no link between the clause and staff records. | FN. **PV**. |
| 148 | Profit appropriation and Reserve Fund | accounts (funds), year-end closing | none (fund *rates* and *utilisation* of sinking/repair funds are checked, `L-FND-*`; the Reserve Fund is only mentioned in `accounting_skill`/`element_setup` wording) | **NI** for appropriation; **PI** for general fund rules | `MH-FUND-*` rules unverified | Fund-rate/utilisation tests in `test_legal_compliance.py`; probe **P06** (executed): a ₹40,000 payment from the Sinking Fund raised `L-FND-USE-01` and `A-FND-BAL-01` | No check that surplus was appropriated to the Reserve Fund as the clause requires at year close; no check of the closing voucher against the clause. | FN. **PV**: the appropriation rule and percentages come from the adopted text and the Act. |
| 149–150 | Writing off irrecoverable dues | accounts, recovery | none (`L-REC-01/02` are recovery-process advisories, not write-off controls) | **NI** | `MH-REC-154B29` rule is unverified and concerns recovery certificates | `test_legal_compliance.py` (recovery checks); probe **P02** (executed): a journal that *credits* Members' Dues (the usual shape of a write-off/waiver) raised **nothing** in Engine A; only `A-MAR-01` (ledger credit not explained by bills, *suspected*) appears at scan time | No approval/authority check on write-offs or waivers; no check that a general-body/committee resolution exists; no ageing/irrecoverability test. | **FN (confirmed)** for unauthorised write-offs. FP risk for `A-MAR-01` (a waiver is legitimate when approved). **PV**. |
| 154–156 | Conveyance, maintenance and inspection | documents, structural audit | none. (The repo has a `structural_audit` module, but the agent has no rule using it.) | **NI** | n/a | `tests/structural_audit` (module-level, not agent) | No check of conveyance documents, maintenance obligations or inspection schedules against the clause. | FN. **PV**. |
| 157 | Repair expenditure limits | vendor (work orders), accounts | `L-EXP-REP-01/02`, `L-EXP-WO-01/02`, `L-EXP-RES(-01)`; rules `MH-EXP-BYELAW157` / `MH-EXP-106C13-LIMIT` / `MH-MODEL-EXP-COMMITTEE-LIMIT`; limit resolved registry-first (verified statute → society's own verified rule → explicit procurement setting → model figure) | **IV** for detection logic; **the figure is unverified** → findings are *potential* | `MH-EXP-BYELAW157` **UNVERIFIED**; the seed itself notes the model clause number is 156(a)/158(a), not 157 | `test_legal_compliance.py`, `test_remediation_legal_approval.py` (D-03), vendor `work_orders` tests | The limit is a membership-slab figure and `member_count` is derived from flats/owners (D-20 fix is documented); the adopted clause's figure and slab are not loaded. | FP/FN depend wholly on the slab: if the adopted limit differs, findings are wrong in both directions. Mitigated: wording says unverified. **PV**. |
| 158–160 | Redevelopment, repairs, insurance and emergency provisions | vendor, accounts | Repair spending shares `L-EXP-*`. **Nothing for redevelopment, insurance cover or emergency provisions.** (The 2026 *draft* rule pack notes that emergency repairs are exempt from prior approval; no code applies it.) | **PI** (repairs) / **NI** (redevelopment, insurance, emergency) | draft/model rules only | as 157 | No insurance-policy tracking or renewal check; no redevelopment approval check; the emergency exemption is not modelled, so emergency repairs can raise a false "approval missing" finding. | FP for genuine emergency repairs; FN for lapsed insurance. **PV**. |

## 3. Other bye-law topics the agent already has rules for (model numbering — to be re-mapped to the adopted copy)

These are **not** clauses of the adopted document. They are the topics the seeded rules cover, with the *model* source they were
written from, so the adopted clause numbers can be attached once the document is loaded. Every one is unverified.

| Topic | Agent rule(s) (finding codes) | Seeded rule(s) | Tested | Note |
|---|---|---|---|---|
| Interest on arrears, ceiling | `L-CHG-INT-01`, `L-CHG-INT-02`, `A-BIL-INT-02` | `MH-CHG-INTEREST-CAP`, `MH-MODEL-CHG-INTEREST-70`, `MH-DRAFT26-CHG-INTEREST` | yes (`test_legal_compliance`, billing `test_interest_*`) | Three different versions by date; none verified. **PV**: which applies. |
| Non-occupancy charges | `L-CHG-NOC-01/02` | `MH-CHG-NONOCC-CAP`, `MH-MODEL-CHG-NONOCC`, `MH-DRAFT26-CHG-NONOCC` | yes | unverified |
| Apportionment of charges | `L-CHG-APP-01/02` | `MH-CHG-APPORTIONMENT`, `MH-MODEL-CHG-APPORTIONMENT`, `MH-DRAFT26-CHG-APPORTIONMENT` | yes | unverified |
| Sinking / repair fund rates and use | `L-FND-SNK-01…04`, `L-FND-REP-01/02`, `L-FND-MIN-01`, `L-FND-USE-01/02`, `A-FND-BAL-01`, `A-FND-INC-01` | `MH-FUND-*`, `MH-MODEL-FUND-*`, `MH-DRAFT26-FUND-*` | yes | unverified |
| Borrowing needs general-body approval | `L-BOR-01` | `MH-BORROW-106C10` | yes | unverified |
| Transfer premium ceiling / entrance fee | `L-TRF-01` | `MH-TRF-PREMIUM-CAP`, `MH-ADM-ENTRANCE-FEE` | yes | unverified |
| Recovery of arrears | `L-REC-01/02` | `MH-REC-154B29`, `MH-DRAFT26-REC-DEFAULTER` | yes | advisory only |
| Resolution authorises spending | `L-EXP-RES(-01)`, resolution amounts check | — | yes | needs resolutions entered in the app |

## 4. Topics with **no** rule at all (candidates to look for in the adopted copy)

General-body/AGM quorum and notice periods as an *accounting* control, tender/quotation requirements for contracts, committee
member disqualification for arrears, investment of surplus funds, membership register accuracy, share-capital accounting,
fidelity/insurance cover, audit-fee limits, financial-statement presentation and the audit-rectification report. None of these has a
rule in the agent today. Whether each is a clause of the adopted document is **unknown** until it is loaded.

## 5. Summary

| Clause group | Status | Main gap |
|---|---|---|
| 141–143 books, records, responsibility | NI | no agent rule |
| 144 petty cash | PI | enforced in accounts, not tied to the clause, not checked by the agent |
| 145 payment method / cheque threshold | NI | confirmed by probe P01 |
| 146 annual finalisation / returns | PI | calendar templates unverified; no close-timing check |
| 147 employee security | NI | no rule |
| 148 profit appropriation / Reserve Fund | NI | no appropriation check |
| 149–150 write-off | NI | no write-off/waiver control (probe P02) |
| 154–156 conveyance / maintenance / inspection | NI | no rule |
| 157 repair expenditure limits | IV (logic), figure unverified | slab not from the adopted clause |
| 158–160 redevelopment / repairs / insurance / emergency | PI / NI | insurance, redevelopment, emergency exemption missing |

**Counts:** 10 clause groups — 0 fully verified against adopted wording (the wording is unavailable), 1 with working detection logic
on an unverified figure, 3 partial, 6 with no agent rule.

---

## 8. Update — re-run against the 2014 model bye-laws, which the society has confirmed it has adopted

**What changed:** the society confirmed (14 Dec 2026) that the **2014 model bye-laws** are its adopted bye-laws. Section 0 above is
therefore superseded as to *which text to use*: the 2014 PDF (`legal/data/model_byelaws_2014.pdf`) is the adopted wording. It is still
**not verified in the Legal Library** by an authorised person, so every rule below stays *suspected / potential*, never confirmed, and
each finding says which clause it rests on.

**Numbering finding (please confirm against the registered copy):** the audit brief numbers the same clauses **one higher** than the
2014 model PDF from bye-law 143 onward. In this document "model" means the PDF's own number.

| Brief | Topic (brief) | 2014 model PDF | Adopted wording (2014 PDF, summarised) | Rule now | Status |
|---|---|---|---|---|---|
| 141 | Books and registers | 140 | Account books and registers listed in bye-law 140 | none | NI — not a measurable obligation the agent can test. **PV** |
| 142 | Separate files | 141 | 33 subjects each kept as a separate file | none | NI. **PV** |
| 143 | Responsibility for records | 142 | Secretary maintains books, registers and records unless the Committee decides otherwise | none | NI (role design, not a data test) |
| 144 | Petty cash limit | **143** | Secretary / authorised employee may keep **at most ₹5,000** at close of day; excess to be banked **within the next three days** | `A-CASH-01` (scan) | **PI** — compares the cash balance today and 3 days ago; day-end balances are not stored |
| 145 | Payment method / cheque threshold | **144** | All payments **above ₹1,500** by **crossed a/c payee cheques** | `R-PAY-CASH-01` | **PI** — flags payments above ₹1,500 made from a cash ledger; cannot tell a cheque from a bank transfer, so bank payments are not judged |
| 146 | Annual finalisation and returns | **145(a),(b)** | Accounts finalised **within 45 days** of the year's close; returns filed by **30 September** | `A-YE-01` (finalisation, new); `L-CAL-01`, `L-AUD-01` (returns, audit — existing, calendar dates) | **PI** — "finalised" is read as "year-end closing recorded" |
| 147 | Employee security | **146** | Paid employees handling cash/securities furnish security under Rule 107B | none | NI. **PV** |
| 148 | Profit appropriation, Reserve Fund | **147** | **25 %** of net profit to the Reserve Fund; dividend ≤ 15 %; honorarium ≤ 15 % of net surplus | none | NI — needs a profit definition under Section 65/66 and Rule 49A. **PV** |
| 149–150 | Write-off of irrecoverable dues | **148–149** | Only dues certified irrecoverable by the Statutory Auditor; needs **General Body sanction**, financing-agency approval if indebted, **Registering Authority** approval (exceptions for A/B-class societies with a Bad Debt Fund) | `R-JRN-03` (write-off wording with no authority), `R-JRN-02` (any credit to members' dues with no authority) | **PI** — checks that authority is *mentioned*, not that it exists. **PV** for the exceptions |
| 154–156 | Conveyance, maintenance, inspection | 153–155 | Conveyance steps; Committee maintains the property; Secretary inspects | none | NI. **PV** |
| 157 | Repair expenditure limits | **156(a)–(c)** | One-time repair spend by the Committee: ≤ ₹25,000 (up to 25 members), ₹50,000 (26–50), ₹1,00,000 (51+); above that, General Body sanction; General Body fixes the no-tender limit | `L-EXP-*` rules (`MH-MODEL-EXP-COMMITTEE-LIMIT`, already correctly cited as 156(a)) | **PI** — emergency exemption still not modelled |
| 158–160 | Redevelopment, repairs, insurance, emergency | 157–159 | Committee carries out works; 158 lists society-borne repairs; **159(a)** insure against calamity, fire, flood, earthquake, third-party liability; 159(b) emergency planning scheme | none | NI. **PV** |

Verification status of every rule above: **UNVERIFIED** (the copy and the rules have not been verified by an authorised person).
A rule is never *confirmed* while its source is unverified.

**Tests run:** `tests/accounts_agent/test_phase3_byelaws.py` (6 tests: cash payment above / at the limit, bank payment, write-off with
and without authority, cash held above the limit and below it, year-end finalisation overdue / inside 45 days / closed).

**Still open for the society:** confirm the +1 numbering offset; have an authorised person verify the PDF in the Legal Library;
decide whether Reserve-Fund appropriation, employee security and insurance should become rules (each needs an interpretation or new
data the system does not hold).
