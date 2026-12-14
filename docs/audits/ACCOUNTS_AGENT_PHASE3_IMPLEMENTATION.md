# Accounts Agent — Phase 3: implementation, changed files, confirmation

## Changed files in Phase 3 (on top of the uncommitted Phase 2 work)

| File | Change |
|---|---|
| `backend/app/modules/accounts_agent/services/rules.py` | `FLAT_TAGGED_KEYS` (P1-04); 8 more `SOURCE_MODELS` entries and `UNVERIFIABLE_SOURCES` (P1-05); new rule `R-SUB-05` (P1-06) |
| `backend/tests/accounts_agent/test_phase3_rule_coverage.py` | new, 44 tests (SQLite) |
| `backend/tests/accounts_agent/test_phase3_real_flows.py` | new, 4 tests on the real billing advance flow |
| `backend/tests/accounts_agent/test_phase3_rule_coverage_pg.py` | new, 4 PostgreSQL tests |
| `docs/CHANGELOG.md` | Phase 3 entry |
| `docs/audits/ACCOUNTS_AGENT_PHASE3_*.md` | these reports |

Application code changed: **one file**, about 35 added lines. No migration, no Flutter, no other module.

## Before / after

See `ACCOUNTS_AGENT_PHASE3_ARCHITECTURE_AND_DEFECTS.md` §2. In one line each:

* P1-04: real advance receipt and set-off — **before** `R-SUB-02` ×2; **after** nothing.
* P1-05: invented `advance_allocation` source — **before** nothing; **after** `R-SRC-02` (and the other 7 types likewise).
* P1-06: Dr Sundry Creditors without a vendor — **before** nothing; **after** `R-SUB-05` (suspected).
* P1-07: 17 untested rules — **after** each has a positive and a negative test.

## Confirmation: existing accounting records were untouched

* `git diff` over `backend/app/modules/{accounts,billing,vendor,developer_advance,amenity,parking,payroll,shares,fd_register}`,
  `backend/alembic` and `mobile/` is **empty**: no posting logic, voucher generation, migration or Flutter change.
* The only application file changed in Phase 3 is the agent's read-only rule module (`rules.py`). The agent still never writes
  to vouchers, entries, ledgers or sub-ledgers; the new rules only create findings.
* No production data, service or configuration was read or touched. All tests ran on throw-away SQLite files and a throw-away
  PostgreSQL 16 instance on a local port, since stopped and deleted.
* `test_detection_of_the_new_rules_never_changes_a_balance` (SQLite) and the PostgreSQL equivalent snapshot every voucher
  entry (account, debit, credit, flat, vendor) and the voucher amount before and after the worker analyses the new findings:
  identical.
* No automatic correction was executed. `R-SUB-05` cannot derive one (422); `R-SRC-*` proposals are acknowledge-only.
* Nothing was committed or pushed.
