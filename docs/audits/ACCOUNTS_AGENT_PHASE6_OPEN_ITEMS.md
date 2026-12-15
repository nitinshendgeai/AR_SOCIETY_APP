# Accounts Agent — open items (P5-03, P2-05, P5-01, P2-03)

| Item | What was done | Verified by |
|---|---|---|
| P5-03 date flake | `tests/accounts/test_outstanding.py` reads the society's date inside each test, not at import. Other test files still have an import-time `TODAY`; same weakness, not changed here. | that file: 5 passed |
| P2-05 Flutter display | `ComplianceScan` + `noAlertRecipients` parsed; dashboard row, alert row and a "Degraded — compliance scan incomplete" state. | **Not run**: Flutter is not installed here. CI is the first check. |
| P5-01 payroll backfill | `scripts/backfill_payroll_payment_source_ids.py`. Dry run by default; `--apply` changes only `vouchers.source_id`, only where the batch hash and net amount both match. Not a migration. | `tests/accounts_agent/test_phase6_scripts.py` |
| P2-03 re-check old events | `scripts/recheck_old_vouchers.py`. Dry run by default; `--apply` adds `voucher.created` events tagged with a token; repeat-safe, capped by `--limit`. Touches no voucher or finding. | same test file |

## Running the tools (by a person, deliberately)
1. Dry run for one society; read the CSV / counts.
2. Take a database backup.
3. Re-run with `--apply`.
Neither tool was run against any real database.

## Known limits
- Payroll backfill matches a batch as payslips of one run with the same paid date, mode and reference. Two payments made in one
  run with identical values would hash differently from what was stored and are reported as skipped, not guessed.
- Re-check can raise new findings on old vouchers (that is its purpose); alerts follow the usual rules.
