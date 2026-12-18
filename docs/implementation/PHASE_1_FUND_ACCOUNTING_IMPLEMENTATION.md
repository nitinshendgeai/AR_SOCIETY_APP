# Phase 1: fund accounting correctness and billing validation

Date: 13 December 2026; final review 14 December 2026. Reference audit: `docs/audits/SOCIETY_FUNDS_ACCOUNTING_AUDIT.md`.
**Update, 17 December 2026: Phase 1 (#414) and the billing lock fix (#415) are merged and deployed. See section 15 for the post-merge verification and what is still outstanding. The status text below is the state at 16 December 2026 and is kept for history.**

Status: the Phase 1 work is committed locally on the work branch (`809c9057`), and `origin/main` as of 15 December 2026 is merged into it (`ebe2dcde`). **Nothing is pushed or deployed. No production data was touched, and the production status correction has NOT been executed.** Follow-up work is committed locally: safe issuing, closed-ledger checks and pending-bill reporting (`05be92d4`, section 13), a prepared status repair (`e4e20687`, section 14), and the migration ancestry correction (section 13). Nothing has been migrated in production and the status repair has not been run.

## 1. Initial state

- Repository at `481985e0` on `main`, equal to `origin/main` after `git fetch`: the same commit as the audit baseline, so D1–D5 were unfixed.
- One untracked file, the audit document. Work branch: `feature/phase1-fund-accounting`.

## 2. Are D1–D5 resolved?

**Yes, all five, within the boundaries in section 10.** The main boundary: the app cannot know that money is meant for a fund when the charge's own setup says it is ordinary income.

| | Defect | Resolution |
|---|---|---|
| D1 | Every Special Levy line credited Other Charges Recovered | The plan names a fund or income ledger. Posting to bills is refused without one. The bill line keeps the ledger, and posting, cancellation and the Accounts Agent follow it. |
| D2 | Additional charges defaulted to income | A new additional charge, single or bulk, must name its ledger. An older unbilled one with none stops the bills until a ledger is chosen. Fines are unchanged. |
| D3 | A custom fund element with no ledger credited income | Bills are refused until a valid fund ledger is chosen. Anything that does not say what it is now asks instead of billing to income. |
| D4 | A fixed head could be billed again for the same days in another cycle | Generation and regeneration refuse a charge head or recurring charge already billed to the flat for an overlapping period. |
| D5 | Charge head effective dates had no effect | Preview and generation use one filter. Both dates are inclusive and judged against the billing cycle, with no pro-rating. Dates are set on the charge head form. |

**Correction to the audit (D5).** The audit said `effective_to` is stored but ignored. The charge-head API had no such field, so the date sent in the audit probe was dropped. The column existed and the calculator ignored it.

## 3. What needs a classification

A name never chooses a ledger. It can only make the app ask. There is one behaviour for anything unresolved: the preview lists it as a blocker and generation is refused. Nothing is billed to income with only a warning.

**Explicit classification or ledger required:**

| Charge | Required when |
|---|---|
| Custom element that is a fund (marked so, or of type Sinking or Repair fund) | it has no fund ledger chosen on it; a custom element never borrows a standard fund ledger |
| Custom element of type Other or Special assessment | nothing says whether it is a fund or income |
| Any element or head with "fund" in its name | the element says nothing (standard fund elements excepted) |
| Hand-typed head (no element) | type is Other or Special assessment, or the name contains "fund" |
| Additional charge entered by hand | always: chosen when added; an older one must be given one before billing |
| Levy instalment | its plan has no ledger |
| Any chosen ledger | it has since been closed |

**Established behaviour kept, with no choice needed:**

| Charge | Credited to |
|---|---|
| Standard maintenance, water, parking and other income heads and elements | their standard ledgers, as before |
| Standard Sinking, Repair, Reserve, Contingency and Education fund elements | their standard fund ledgers |
| Hand-typed head of type Sinking or Repair fund | the standard fund ledger |
| Custom element or head classified as operating income | the ledger chosen on it; with none chosen, the standard income ledger for its type |
| Fines and late interest | unchanged |
| Charges raised by other modules (amenity bookings, parking violations) | unchanged |

**Who can classify.** A charge head or element: admin or committee only. An additional charge: manager and above. A manager who adds an "Other" head therefore needs an admin or committee member before it can bill.

## 4. Where the ledger is stored

`maintenance_elements.credit_ledger_id` already existed before this phase (migration `f6b8d0e2a4c6`), which is why the new migration does not list it. It was set only by the Accounts Agent's element review; the element API and form now write it too.

| Step | Custom element | Hand-typed head | Additional charge or levy |
|---|---|---|---|
| Entered on | Maintenance Elements form | Charge head form | Charge sheets, levy form |
| API | `POST`/`PATCH /billing/elements` | `POST`/`PATCH /billing/charges` | `/billing/flat-charges…`, `/levy-plans…` |
| Stored | `maintenance_elements` | `maintenance_charge_configs` | `flat_charges`, `levy_plans` |
| Preview | `head_credit` | `head_credit` | `flat_charge_credit` |
| Fixed on the bill | `invoice_line_items.credit_ledger_id` | same | same |
| Posting (at issue) | `postings.stored_ledger` | same | same |
| Cancellation | the voucher is reversed, so the same ledger is debited | same | same |

The element path is tested end to end, including a later change of mapping (old lines and the reversal stay on the original ledger) and clearing it (bills stop).

## 5. Bills made before the upgrade

Posting happens when a bill is **issued**. A bill generated but not issued before deployment is refused at issue when any line would not post where today's classification says. This includes old unclassified additional charges and levy instalments. To finish it: choose the ledgers, regenerate the cycle, issue. A ledger can be chosen for a charge or instalment that already sits on such a bill. Cancelling the new bill reverses the ledger it was posted to.

- Old bills with only standard heads, fines or other-module charges issue as before.
- **A payment recorded on a never-issued bill** moves it past "issue", and the accounts sync (also run by some reports) would post it. The sync now leaves such a bill unposted when it has an unclassified line, and reports it as a posting failure. A part-paid one is finished by cancelling it (the money returns to the member's credit), choosing the ledger and regenerating. A **fully paid** one cannot be cancelled. It is finished from the charge head, not by a journal: choose the ledger the line is already credited to (for a hand-typed head of type "other", Other Charges Recovered) on the charge head, then run the accounts sync. This is tested (`test_choosing_the_ledger_the_line_already_posts_to_clears_the_pending_bill_once`). Choosing a **different** ledger does not work for such a bill: its old line cannot be moved from the app, and the entry stays pending (`test_a_different_ledger_cannot_be_chosen_for_a_bill_that_is_already_paid`); that needs an engineering data correction, approved separately. A manual journal is **not** a way out: manual journals debiting Members' Dues are refused.
- Bills already issued, and their vouchers, are not changed.

## 6. Accounting entries

Regression case: a ₹2,00,000 levy for a fund over two flats.

| | Dr | Cr |
|---|---|---|
| Before | Members' Dues ₹2,00,000 | Other Charges Recovered (income) ₹2,00,000 |
| After, purpose is a fund | Members' Dues ₹2,00,000 | the chosen fund ledger ₹2,00,000 |
| After, purpose is income | Members' Dues ₹2,00,000 | the chosen income ledger ₹2,00,000 |

Verified by test on the actual vouchers: every voucher balances, the Trial Balance and Balance Sheet balance, and a fund shows on the Balance Sheet and not in Income and Expenditure. A receipt does not move the fund. Cancelling a bill reverses the same fund ledger.

## 7. Changes

**Database.** Migration `backend/alembic/versions/e7a9c1d3f5b8_charge_credit_ledger.py` (after `f3b5d7a9c1e4`; see section 13). All columns nullable, no backfill, no existing row rewritten.

| Table | New column |
|---|---|
| `maintenance_elements` | `is_fund_contribution` |
| `maintenance_charge_configs` | `credit_ledger_id` |
| `levy_plans` | `credit_ledger_id` |
| `flat_charges` | `credit_ledger_id` |
| `invoice_line_items` | `credit_ledger_id`, `charge_config_id`, `flat_charge_id` |

**API.**

| Endpoint | Change |
|---|---|
| `GET /billing/credit-ledgers/{society_id}` | New |
| `POST /billing/flat-charges`, `/bulk` | `credit_ledger_id`, **required for additional charges** |
| `POST /billing/flat-charges/{id}/ledger` | New: choose a ledger for a charge not on an issued bill |
| `POST /billing/elements`, `PATCH /billing/elements/{id}` | `is_fund_contribution`, `credit_ledger_id` |
| `POST /billing/charges`, `PATCH /billing/charges/{id}` | `effective_from`, `effective_to`, `credit_ledger_id` |
| `GET /billing/cycles/{id}/preview` | `blockers` |
| `POST`/`PUT /levy-plans`, `/preview` | `credit_ledger_id` |
| `POST /levy-plans/{id}/post` | Optional `{credit_ledger_id}`; **422 when the plan has no ledger** |
| Generate, regenerate, issue | New 422 (unclassified) and 409 (already billed) |

**App** (existing components; English, Hindi, Marathi).

- "Credit to" selector: levy form and posting dialog, additional charge sheets, element form, and the form of a hand-typed charge head.
- Charge head form: "Starts on" and "Ends on" date pickers, with an end-before-start check.
- "Choose ledger" on an additional charge that needs one.
- Element form: "Money collected is". Preview lists blockers and disables Generate.
- Small fix on the same form: the "Type" dropdown overflowed at phone width in a widget test.

**Duplicate protection.** No database unique constraint: "overlapping period" spans two tables and must ignore cancelled bills. Generation locks the society row, then the cycle. Without that lock the test still did not double-bill, because both runs picked the same invoice number and one failed on its unique constraint with an unhelpful message.

## 8. Test results

All runs completed on 14 December 2026 against the final code. "Baseline" is untouched `481985e0`.

| Run | Passed | Failed | Skipped |
|---|---|---|---|
| Backend, full suite, SQLite | 2,927 | 4 | 11 |
| The 2 files holding those 4 failures, with a `pdftotext` stand-in | 16 | 0 | 0 |
| Backend, full suite, PostgreSQL 16.2 | 2,906 | 25 | 11 |
| Baseline, full suite, PostgreSQL 16.2 | 2,866 | 25 | 11 |
| Agent PostgreSQL integration tests | 10 | 0 | 0 |
| CI script self-tests, including the drift case | 15 | 0 | 0 |
| Flutter tests | 1,254 | 0 | 0 |
| `flutter analyze --no-fatal-infos` | exit 0: no errors or warnings (585 info notes) | | |
| Manual walk-through on a device or browser | **not run** | | |
| Android field build | **not run** | | |

- **4 SQLite failures** (3 bye-law, 1 contract review): `pdftotext` is not installed here. The baseline has the same 4.
- **25 PostgreSQL failures** (checklist, assets, vehicle and resident constraints, master removal, developer advance help): the baseline fails the identical list. The ordinary suite is written for SQLite and was pointed at PostgreSQL with a temporary copy of `conftest.py`. They are not investigated or fixed here.
- **11 skips** in a full run: the drift self-test and the 10 agent PostgreSQL tests, both run on their own lines above.
- The PostgreSQL full runs used the `pdftotext` stand-in (built on `pdfminer`, not the real tool).
- 40 new backend tests, 11 new Flutter tests.

**PostgreSQL 16.2** (throwaway local cluster; CI uses the `postgres:16` image):

- `check_migrations.py graph` and `full` passed: one head, empty database to head with no drift, downgrade and upgrade, earlier revision to head, readiness check.
- **Upgrade of representative data** built by the untouched old code: issued, part-paid, cancelled and unissued bills, 5 vouchers, a levy, additional charges and a fine. Through upgrade, downgrade and upgrade again, every existing row of 14 tables was identical (voucher totals ₹5,400 Dr and Cr) and no new column was filled.
- **After the upgrade**, replayed with the final code: the expected blockers were listed, the old draft was refused, then classified, regenerated, issued, and the next period billed. The 5 old vouchers were unchanged and the Trial Balance balanced.
- **Concurrency:** 25 rounds of two cycles for the same days generated at once: one succeeded and one got "Already billed" each time; nothing was billed twice.
- **Preflight queries** (section 11) all ran read-only on the pre-upgrade schema. Queries 1–6 returned what had been planted; query 7 had nothing planted and returned no rows.

## 9. Files changed

31 modified files, and new files:

- `backend/alembic/versions/e7a9c1d3f5b8_charge_credit_ledger.py`
- `backend/app/modules/billing/services/credit_ledger.py`
- `backend/tests/billing/test_fund_accounting.py`, `ledgers.py`, `periods.py`
- `mobile/lib/features/maintenance_billing/presentation/widgets/credit_ledger_field.dart`
- `mobile/test/fund_accounting_ui_test.dart`
- this report (and the audit document, untracked from the earlier audit)

Existing billing and levy tests were updated where the rules changed: they now choose ledgers, and give each cycle its own dates.

## 10. Remaining limitations

- **The app cannot guess intent.** A head or custom element whose type is ordinary income (for example Maintenance) bills to income without asking unless its name contains the English word "fund". "Corpus" or "निधी" typed that way is not caught. Review heads once after deployment.
- **The name check also over-asks:** an income charge with "fund" in its name needs one choice.
- **Old history is not reclassified.** Amounts already posted to Other Charges Recovered stay there. Any correction is a journal entry for the auditor to approve. Closed years were not touched.
- **Old bills are matched by wording** (duplicate check and issue check). A head renamed since then may not be recognised.
- **A bill fully paid without ever being issued, with an unclassified line, stays unposted** until the head's ledger is confirmed as above. It cannot be issued, cancelled or regenerated, and billing has no receipt reversal. If the right ledger is not the one the line already posts to, it cannot be corrected from the app. An earlier version of this report said an auditor-approved journal entry would do it; that was wrong, because manual journals debiting Members' Dues are refused. Preflight query 7 finds candidates (production had none on 14 December 2026).
- **A bill issued before the upgrade that never got a voucher** is posted by the old rules when the accounts are synced, so an old levy on it still goes to income.
- **Downgrade loses the choices** made after upgrading. Posted vouchers are unaffected.
- **Old app builds** have no ledger selector: adding an additional charge or posting a levy without a ledger fails with a clear message until updated. Other edits work, and saving a levy draft from an old build keeps its ledger.
- **Behaviour change from D5:** a head with a future start date or a past end date stops being billed.
- Server messages in blockers are English only. The new Hindi and Marathi app text needs a native reader.
- **Found, not fixed (not Phase 1 code):** on a phone, for admin or committee users, the "Waive interest" button on the Fines & Charges tab fails to lay out (`interest_waivers_section.dart`: the phone theme gives it infinite width inside a row). Seen in a widget test, not on a device. "Choose ledger" is on the same tab, so check it before release.
- A billing cycle still needs at least one charge head; it cannot bill only levies or additional charges.
- Not tested: a manual walk-through on a device or browser, and the Android field build.

## 11. Deployment and rollback

**Deploy**

1. Back up the database.
2. Run the read-only queries below and plan the choices. They work on the schema before the migration.
3. Run `alembic upgrade head`, and release the backend and the app together.
4. Choose the ledgers, then regenerate any unissued cycle that is refused at issue.

```sql
-- 1. levy instalments waiting for a bill: each plan must be posted again with a ledger after the upgrade
select f.society_id, p.title as levy, count(*) as instalments, sum(f.amount) as amount
  from flat_charges f
  left join levy_plans p on p.society_id = f.society_id and f.title like p.title || ' — instalment %'
 where f.is_active and f.status::text = 'active' and f.charge_type::text = 'special_assessment'
 group by 1, 2 order by 1, 2;
-- 2. additional charges entered by hand and not yet billed: each needs a ledger chosen
select society_id, id, title, amount, recurring from flat_charges
 where is_active and status::text = 'active' and kind::text = 'extra' and source_type is null
   and (charge_type is null or charge_type::text = 'other') order by society_id, title;
-- 3. hand-typed charge heads that will need 'Credit to'
select society_id, name, charge_type from maintenance_charge_configs
 where is_active and element_id is null and charge_type::text not in ('sinking_fund', 'repair_fund')
   and (charge_type::text in ('other', 'special_assessment') or lower(name) like '%fund%') order by society_id, name;
-- 4. charge heads made from an element that will need the element classified
select distinct e.society_id, e.name as element, c.name as head
  from maintenance_charge_configs c join maintenance_elements e on e.id = c.element_id
 where c.is_active and e.credit_ledger_id is null
   and ((not e.is_system and (e.category::text in ('other', 'special_assessment', 'sinking_fund', 'repair_fund')
                              or lower(e.name) like '%fund%' or lower(c.name) like '%fund%'))
        or (e.is_system and e.code not in ('sinking_fund', 'repair_fund', 'reserve_fund', 'contingency_fund', 'education_fund')
            and lower(c.name) like '%fund%')) order by 1, 2;
-- 5. charge heads whose start or end date will now be applied
select society_id, name, effective_from, effective_to from maintenance_charge_configs
 where is_active and (effective_from > current_date or effective_to is not null) order by society_id, name;
-- 6. bills made but not yet issued (some may have to be regenerated before they can be issued)
select society_id, cycle_id, count(*) as bills from maintenance_bills
 where is_active and bill_status::text = 'generated' group by 1, 2 order by 1;
-- 7. money recorded on a bill that was never issued (settle these before deploying: see section 10)
select society_id, invoice_number, bill_status, paid_amount, total_amount from maintenance_bills
 where is_active and issued_at is null and bill_status::text in ('partially_paid', 'paid', 'overdue') order by 1, 2;
```

**Roll back:** redeploy the previous backend and app. The extra nullable columns can stay, so no downgrade is needed. Run `alembic downgrade f3b5d7a9c1e4` (production's revision before this change) only if the schema must match the old code exactly. Do not use `d6f8b0c2e4a7`: it is older than main's Accounts Agent heartbeat migration `f3b5d7a9c1e4` and would remove that table too. This relies on `e7a9c1d3f5b8` following `f3b5d7a9c1e4`, as corrected in section 13.

## 12. Scope

Phase 2–5 items were **not** implemented: fund utilisation or spending limits, project or work-order fund management, general body resolution linkage, flat-wise or fund-wise registers and reports, Sinking Fund Register, FD reconciliation, transfer premium or Reserve year-end corrections, the 25% year-end check, new fund metadata or module, bye-law or approval-policy changes, and historical backfill.

## 13. Follow-up: issuing, closed ledgers, pending bills, migration order (15 December 2026)

**Why.** On 14 December 2026, 342 production bills (340 paid in full, 2 part paid) were stored as "issued". The money, allocations and ledger entries were right; only the status was wrong. Cause: overlapping "Issue All" requests each held a list of generated bills; notifications and audit entries committed after every bill, and `_issue` never re-read the bill, so a later run wrote "issued" over "paid" or "partially_paid". Each affected bill has 2 to 4 issue events less than half a second apart.

**Issuing now.** Each bill is locked (`SELECT … FOR UPDATE`) and its status read again under the lock; only a `generated` bill is issued. The notification and audit helpers take `commit=False` here, so nothing releases the lock early; there is one commit per bill, after its voucher, settlement, notices and audit entry. Issuing a bill twice is refused with "already issued", "already paid" or "already part paid"; a paid or part-paid bill is never downgraded; there is one voucher, one notice and one audit entry per bill.

**Issue All.** Every candidate bill is checked first (lines say where the money goes, the chosen ledger is open, an amount has lines). If any fails, **nothing is issued** and the error names each bill and its reason. After that, each bill is locked and re-read as above, and the response lists every bill: `issued`, `already_issued`, `already_paid`, `skipped`, `failed` or `not_attempted`, with `complete`. An unexpected failure stops the run: bills already issued stay issued, the failing bill is rolled back, the rest are `not_attempted`, and the app shows the message instead of a success toast. Running Issue All again continues with the rest. Tests: `tests/billing/test_issue_safety.py` and, on a real PostgreSQL, `tests/billing/test_issue_concurrency_pg.py` (two overlapping runs; the second waits for the first's lock, then skips the bill).

**Closed ledgers.** Issuing checks the ledger saved on each line, and the element's ledger for lines without one; a closed or missing ledger refuses the issue (single and bulk) with the bill and ledger named. Posting (`post_bill`) checks again in the same transaction, and `build_voucher` refuses any new voucher on a closed ledger. A ledger that was chosen and has since been closed is never replaced by the standard ledger. Cancelling a bill and reversing a voucher still work, because the reversing entry is exempt. Regenerating a cycle already refused a closed ledger. Reopening the ledger lets the same operation go through. Side effect: the `build_voucher` rule applies to every new voucher, so a closed bank or cash ledger also refuses a new receipt voucher; the receipt is kept and its posting stays on the pending list until the ledger is reopened.

**Closed deposit ledger: date correction and reinstatement.** Correcting a payment's date, or reinstating a rejected payment, cancels its entry in the books and posts it again. If the cash or bank ledger it was paid into has since been closed, the new entry cannot be posted, and an earlier version of this change would have cancelled the old entry and still answered 200, leaving the receipt out of the books. Now both operations check the ledger first and are refused with 409 ("paid into 'X', which is closed … Reopen 'X' in the Chart of Accounts, then try again. Nothing was changed."). The check, the cancellation and the new entry run in one savepoint, and the operation is undone if the new entry is not in the books afterwards, so the live entry, the payment, its allocations and its date stay as they were. Nothing is redirected to another ledger. A status change that posts nothing new (for example pending to reconciled) is not blocked. Tests: `tests/billing/test_payment_date_closed_ledger.py` and a PostgreSQL case in `test_issue_concurrency_pg.py`.

**Pending bills.** A bill paid before it was issued is listed as "Paid before it was issued, and not in the books", followed by the real reason (for example "say whether these are funds or income - …"), not "Issued, but not in the books". The count and the list use the same query. Repeated syncs post nothing twice.

**Migration order (resolved, 16 December 2026).** `f3b5d7a9c1e4` (production) and `e7a9c1d3f5b8` (this branch) both had parent `d6f8b0c2e4a7`, giving two heads. Only the `down_revision` of `e7a9c1d3f5b8` was changed (and the `Revises:` line in its docstring), to `f3b5d7a9c1e4`. The ancestry is now `d6f8b0c2e4a7 → f3b5d7a9c1e4 → e7a9c1d3f5b8`, one head. The revision ID, the migration operations and `f3b5d7a9c1e4` are unchanged, and no merge migration was added. The earlier demo database (owner approved discarding it) was archived and left untouched; it is at `e5c7e9a1b3d6`, an ancestor of the new head, so it upgrades normally.

Local validation (PostgreSQL **18.3**, throwaway database): `alembic heads` shows one head; `alembic history` is linear; upgrade from an empty database to head, `downgrade -1` (`e7a9c1d3f5b8 → f3b5d7a9c1e4`), and upgrade to head again all succeed; `scripts/ci/check_migrations.py full` passes all five stages; the three migration-head tests that failed before now pass (`tests/ci` 15, `tests/security/test_health_and_migrations.py` and `tests/db` 16). Full backend suite: 3,095 passed, 1 skipped, 4 failed; the 4 are Accounts Agent PDF/bye-law tests that need `pdftotext` and `tesseract`, which are missing on the local machine (they fail on a clean `origin/main` too).

**Still outstanding: PostgreSQL 16 validation in CI** (migration checker, the PostgreSQL-only test step expecting 41 tests with none skipped, and the PDF/bye-law tests with poppler and tesseract installed). Production has not been migrated, and the production stale-bill repair (section 14) has not been run.

## 14. Follow-up: one-off repair of the stale statuses (prepared, not run)

`backend/scripts/repair_stale_issued_bill_statuses.py`. Dry run by default; `--apply` needs `--expect-paid` and `--expect-part-paid` from a dry run. Run it **only after** the issuing fix is deployed and verified. It changes only `maintenance_bills.bill_status` of bills that are active, stored as `issued` and paid something, setting `paid` (paid in full) or `partially_paid`, and writes one audit-log row per bill (before and after). It skips, and refuses to apply while any candidate is skipped, a bill whose paid amount is not explained by its receipts and allocations, with a reversed or released payment, overpaid, or without exactly one live voucher (Members' Dues line equal to the bill) and one live voucher for each payment applied to it. One transaction at REPEATABLE READ on PostgreSQL: the candidate bill rows are locked, the plan is made again from the locked rows and must match bill for bill, and after the update it re-reads and rolls back unless amounts, payments, vouchers, ledger entries, dues trackers and bill counts by status are exactly as expected. A bill changed by someone else meanwhile makes the database refuse the repair and everything rolls back (tested with a real concurrent update). A second run finds nothing. There is no "disputed" bill status in this application.

**`paid_at`.** Of the 342, the 340 paid in full have `paid_at`; the 2 without it are the 2 part paid. That is normal: the application sets `paid_at` only when a bill is paid in full (`billing_service.py`, `_apply_payment_to_bill`), never for a part payment (all 9 correctly stored `partially_paid` bills also have none), and nothing in the application reads it. So no timestamp is needed or invented, and the script leaves `paid_at` alone. No additional data correction is required.

Dry run against production (read-only, 15 December 2026): 342 candidates, 340 to `paid` (billed and paid ₹12,83,909.45), 2 to `partially_paid` (billed ₹7,581.08, paid ₹4,521.00, still owed ₹3,060.08), 0 skipped. All 342 are in one society; their payments are all allocations (₹12,88,430.45), no direct receipts or developer adjustments. **The repair has not been run.** It is to be scheduled only after the issuing fix is deployed and verified.

## 15. Post-merge deployment verification (17 December 2026)

Read-only. No code, data, ledger mapping or environment was changed, no migration or repair was run, and nothing was deployed by this check. Scope: PR #414 (Phase 1 fund accounting) and PR #415 (bill locking).

**GitHub**
- `main` HEAD: `e5c9dc0b5aee38303ae63f369b5e63cace3f8496` (#417, dashboard billing-cycle selector).
- #414 merge commit `48c299e2c79a37a511835289961b8f62284e4494` (16 Dec, 05:22Z). #415 merge commit `42030a57c8437670ebf9bd7e206498f94656c0d5` (17 Dec, 09:10Z). Both are ancestors of `main` (`git merge-base --is-ancestor`).
- Merged after #415: `1e8eb4c` (#416, receipt-number serialisation) and `e5c9dc0` (#417, dashboard).
- CI on HEAD: all check runs and workflow runs succeeded, including Backend tests, Migrations (PostgreSQL 16), Flutter and the APK builds. The `*_pg` concurrency tests (issue, payment locking, receipt numbers, stale-status repair) are excluded from the main backend job and run in the Migrations job, which passed. This closes the "PostgreSQL 16 validation in CI" item in section 13.

**Railway** (from GitHub deployment records; there is no Railway API access)
- Project "giving-beauty", environment "production". Backend `AR_SOCIETY_APP`, web `superb-charm`, and `accounts-agent-worker` all report success for HEAD (GitHub deployment `8628894579`, created 10:23Z, latest status `success` 11:03Z). Earlier deployments exist for both PR merge commits, so both PRs are deployed.
- Not verified: Railway's own deployment IDs and build logs.

**Stage C: production migration (accepted and closed)**
- Production `/health` reports migration revision `e7a9c1d3f5b8`, verified twice about 30 minutes apart, with `up_to_date: true`. `/health/ready` returns HTTP 200.
- Code head at `e5c9dc0` is `e7a9c1d3f5b8`, its only head (158 revisions).
- Ancestry is intact: `d6f8b0c2e4a7` -> `f3b5d7a9c1e4` -> `e7a9c1d3f5b8`.
- Not independently verified: the exact row count of the `alembic_version` table. The `/health` report lists a single current revision.

**Code review results (no production data used)**
- Fund contributions: repair, sinking, reserve, contingency and education fund lines credit the fund ledgers (liability accounts 1101 to 1106), never income. A fund-type line with no ledger stops billing. Vouchers must balance before saving. Each fund has its own ledger account.
- Issuing: bill row locked and status re-read; only a `GENERATED` bill can be issued, so paid and part-paid bills are not downgraded; Issue All checks every bill first, then reports each bill's outcome.
- Payment concurrency: `record_payment`, `create_online_payment_submission`, `cancel_bill`, `allocate`, `_release`, and the developer-advance `adjust_bill` and `reverse_adjustment` lock the bill before validating or changing paid state. Bills lock in id order after the receipt-series lock; a 5 s lock timeout returns a retryable 409.
- Closed ledgers: new postings to closed fiscal years and inactive ledgers are refused; reversals and closing vouchers are exempt; payment date correction and reinstatement against a closed ledger are tested as refused with nothing changed.
- Minor: `BillingService._lock_bill` (issuing) takes its row lock without the 5 s timeout.

**Outstanding**
1. **Railway logs.** Read-only log access is needed to check for lock-timeout 409s, posting errors and migration errors since the deployments on 17 Dec.
2. **Stale-bill counts.** A read-only production database connection and a fresh dry-run of `backend/scripts/repair_stale_issued_bill_statuses.py` are needed. The 342 / 340 / 2 figures in section 14 are from 15 Dec and are not current. The repair has not been run and must not be run with `--apply` until a fresh dry-run is reviewed and separately approved.
3. **Major Repairs Fund mapping.** Mapping a Major Repairs Fund Contribution to ledger 1104 (`major_repair_fund`) needs committee or accountant confirmation. There is no standard element for it today, and the sinking fund element ("major structural repairs") maps to 1102. No mapping was changed.
