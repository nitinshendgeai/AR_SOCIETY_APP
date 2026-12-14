# Accounts Agent audit probes (read-only, throw-away databases only)

These files back the claims in `docs/audit/ACCOUNTS_AGENT_*.md`. They change nothing in the application.

## `test_audit_probes.py` — observation tests P01–P07 (SQLite, like CI)
Copy it next to the other agent tests and run it alone (the backend test suites share one SQLite file, so never run two pytest processes at once):

```bash
cp docs/audit/accounts_agent_probes/test_audit_probes.py backend/tests/accounts_agent/
cd backend
DATABASE_URL="sqlite:///./test_probe.db" SECRET_KEY="test-secret-test-secret-test-secret-0123" \
  python -m pytest -q -p no:cacheprovider -s tests/accounts_agent/test_audit_probes.py
rm -f tests/accounts_agent/test_audit_probes.py test_probe.db
```

Each test prints what the agent did (`P01 engine: [...] scan: [...]`) and asserts that *observed* behaviour, so a later fix will make the
matching probe fail and show that the gap closed. They are not requirements.

## `e2e_pg.py` — end-to-end scenarios S1–S6 on PostgreSQL 16
Use a **throw-away** database only.

```bash
createdb audit_e2e
cd backend
export DATABASE_URL="postgresql://postgres@localhost:5432/audit_e2e" SECRET_KEY="test-secret-test-secret-test-secret-0123" APP_ENV=test SCHEDULER_ENABLED=false PYTHONPATH=.
python -m alembic upgrade head
python ../docs/audit/accounts_agent_probes/e2e_pg.py /tmp/e2e_pg_output.json
```

`e2e_pg_output.json` is the output of the audit run. Scenarios: S1 duplicate payment → finding → auto-prepared proposal; S2 cross-society approval and stale
voucher; S3 approval by a second person, verification, audit trail, double approval; S4 dead-letter, requeue, acknowledge; S5 two compliance scans,
isolation, dashboard; S6 the voucher's own maker approving the agent's correction of it.
