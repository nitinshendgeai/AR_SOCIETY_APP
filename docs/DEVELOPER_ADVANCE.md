# Developer Maintenance Advance

Advances that residents paid to the developer for maintenance are brought into the society's books, used automatically
against maintenance bills, and recovered from the developer. It extends the existing accounting engine
(`AccountsService.build_voucher`, `BillingService`, `FinancialReports`, `member_ar`); there is no second engine.

## 1. Architecture assessment (what the repository already had, and what was added)

| Area | Existing, reused | Added |
|---|---|---|
| Vouchers | `AccountsService.build_voucher`, `Line(flat_id, entity_account_id)`, reversal via `reversal_of_id` | Voucher sources `developer_advance_opening`, `developer_advance_adjustment`, `developer_recovery`, `developer_recovery_allocation`, `developer_settlement`, `developer_advance_reversal` |
| Chart of accounts | `chart_of_accounts.py` system ledgers | `developer_advance_recoverable` (asset), `resident_advance_liability` (liability), `developer_recovery_unapplied` (clearing) |
| Sub-ledgers | `EntityAccount` per flat | Types `DEVREC`, `DEVADV`; one sub-ledger per flat under each control account, no ledger per flat in the chart |
| Billing | `_issue`, `cancel_bill`, `DueTracker` | `_adjust_developer_advance` after posting and before credit allocation; cancel reverses the adjustment first |
| Resident ledger | `member_ar.statement` | `developer_advance` section and a `kind` on each ledger line |
| RBAC | `rbac_seed`, `require_permission` | 9 permissions and role grants, seeded by migration |
| Reports | `FinancialReports` | Trial Balance and Balance Sheet unchanged: they show the two control accounts consolidated |

New tables (migration `a7c3e9d1b5f2`, additive and idempotent): `developers`, `developer_advance_batches`,
`developer_advance_records`, `developer_advance_adjustments`, `developer_recoveries`,
`developer_recovery_allocations`, `developer_advance_movements`, `developer_advance_events`,
`developer_advance_documents`.

## 2. Accounting

| Event | Entry |
|---|---|
| Opening, per flat | Dr Developer – Maintenance Advance Recoverable / Cr Resident – Maintenance Advance Liability. No bank. |
| Bill adjustment | Dr Resident – Maintenance Advance Liability / Cr Resident Receivable (Members' Dues). No receipt. |
| Recovery, flat-wise | Dr Bank / Cr Developer Recoverable |
| Recovery, bulk | Dr Bank / Cr Developer Recovery Unapplied; later Dr Unapplied / Cr Recoverable per flat |
| Authorised settlement | Dr a chosen non-bank ledger / Cr Developer Recoverable (reason, reference and approval required) |
| Any correction | A mirror reversal voucher. Posted vouchers are never edited or deleted. |

The developer recoverable does **not** fall when a bill is adjusted; it falls only on a recovery or a documented
settlement. The flat-wise movement table (`developer_advance_movements`) carries flat, resident, bill, voucher and
period and is reconciled against the General Ledger by the reconciliation screen (controls C1–C9). Nothing is
auto-corrected.

## 3. Workflow and controls

Import (provisional) → verify → submit (control total must match) → handover acceptance recorded → approve
(a different user from the importer) → post (one atomic voucher). Nothing is posted before approval. Failed posting
rolls back and leaves the batch `APPROVED`.

Adjustment engine: eligibility (advance period covers the bill period, posted, balance remaining, resident on record
still in the flat), oldest advance first, partial adjustments allowed, idempotent (`idempotency_key` unique per
society, partial unique index on live bill/advance pairs), concurrency-safe (guarded `UPDATE … WHERE remaining >= x`,
`CHECK remaining BETWEEN 0 AND recognised`), tenant-safe (other society's data returns 404). A resident change holds
the advance (`needs_owner_review`) until reassigned.

## 4. API (`/api/v1/developer-advance`)

Dashboard; developers; import template, import, import file, error CSV; batches (list, detail, verify, submit,
handover, approve, reject, preview, post); records (list, detail, patch, reject, reverse, reassign resident,
documents); adjustments (list, bill settlement, adjust bill, adjust open bills, reverse); recoveries (list, record,
allocate, reverse allocation, reverse, settlements); reports (`/reports/{key}`, `?format=xlsx`); reconciliation;
drill-down. Each route is guarded by its permission.

Permissions: `view_developer_advance`, `import_developer_advance`, `verify_developer_advance`,
`approve_developer_advance`, `post_developer_advance`, `view_advance_adjustments`, `record_developer_recovery`,
`allocate_developer_recovery`, `reverse_developer_advance`.

## 5. Bill presentation

Settlement method `DEVELOPER_ADVANCE_ADJUSTMENT`; derived states UNPAID / PARTIALLY_SETTLED / SETTLED / CANCELLED
(the `BillStatus` enum is unchanged). Notice: "This maintenance demand has been settled against an advance
previously paid to the developer. No new payment was received by the society for this adjustment."

## 6. Flutter

Accounts → Developer Maintenance Advance (`/accounts/developer-advance`): dashboard, migration batches,
flat-wise register, adjustment register, recovery, reconciliation. Balances are shown as the server sends them.

## 7. Deployment

1. Deploy the backend and run `alembic upgrade head` (adds the tables and seeds the 9 permissions and role grants).
2. The three ledgers and per-flat sub-ledgers are created lazily on first use.
3. Roles with custom permission sets must be granted the new permissions in Roles & Permissions.
4. Rollback: the migration only adds objects; downgrade drops the new tables. Do not downgrade once vouchers exist.

## 7b. In-app guidance

All guidance (28-chapter manual, field help, 12-step wizard, error guide, FAQ, role guides) is defined once in
`backend/app/modules/developer_advance/help_content.py`. The wizard state comes from `services/guidance.py`
(`GET /developer-advance/society/{id}/guide`). Rebuild the Help Guide section after editing the content:
`python backend/scripts/docs/build_developer_advance_guide.py` (`--check` is enforced by a test). The PDFs of the
guide are rebuilt separately by printing the HTML.

## 8. Known limits

- Real multi-process concurrency (Postgres `FOR UPDATE`) is not exercised by the SQLite test harness; it is covered
  by the guarded atomic update, the unique keys and the CHECK constraint.
- Flutter `analyze`, `test` and the web build were not run: no Flutter SDK was available in the build environment.
- Reversing or reassigning a posted advance record has no screen yet (API only); the guide says so.
