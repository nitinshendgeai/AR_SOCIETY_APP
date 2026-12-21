"""The CI helper scripts must FAIL when they should: a CI check that cannot fail is worse than none.

Covers scripts/ci/check_migrations.py (migration history and schema drift) and scripts/ci/check_test_results.py
(guards against a false-green test run). The drift test needs a PostgreSQL server and is skipped unless
MIGRATION_TEST_ADMIN_URL is set (the CI migration job sets it); everything else runs anywhere.
"""
import contextlib
import socket
import importlib.util
import os
import subprocess
import sys
import textwrap
import uuid
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]
SCRIPTS = BACKEND / "scripts" / "ci"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mig = _load("check_migrations")
res = _load("check_test_results")


def _migration(versions: Path, rev: str, down, name="m"):
    down_src = "None" if down is None else repr(down)
    (versions / f"{rev}_{name}.py").write_text(textwrap.dedent(f'''
        """{name}"""
        from alembic import op
        revision = {rev!r}
        down_revision = {down_src}
        branch_labels = None
        depends_on = None
        def upgrade(): pass
        def downgrade(): pass
    '''))


def _history(tmp_path, spec):
    """spec: list of (revision, down_revision). Returns the script_location."""
    loc = tmp_path / "alembic"
    (loc / "versions").mkdir(parents=True)
    for rev, down in spec:
        _migration(loc / "versions", rev, down)
    return loc


# ── migration graph ──────────────────────────────────────────────────────────

def test_the_real_migration_history_is_valid():
    assert mig.check_graph() == []


def test_a_straight_chain_is_valid(tmp_path):
    assert mig.check_graph(_history(tmp_path, [("a1", None), ("b2", "a1"), ("c3", "b2")])) == []


def test_two_heads_are_rejected(tmp_path):
    problems = mig.check_graph(_history(tmp_path, [("a1", None), ("b2", "a1"), ("c3", "a1")]))
    assert any("exactly one head" in p for p in problems), problems


def test_a_missing_parent_is_rejected(tmp_path):
    problems = mig.check_graph(_history(tmp_path, [("a1", None), ("b2", "ghost")]))
    assert any("ghost" in p and "does not exist" in p for p in problems), problems


def test_a_duplicate_revision_id_is_rejected(tmp_path):
    loc = _history(tmp_path, [("a1", None), ("b2", "a1")])
    _migration(loc / "versions", "b2", "a1", name="copy")           # a second file claiming revision b2
    problems = mig.check_graph(loc)
    assert any("more than one file" in p for p in problems), problems


def test_an_empty_or_missing_history_is_rejected(tmp_path):
    (tmp_path / "alembic" / "versions").mkdir(parents=True)
    assert mig.check_graph(tmp_path / "alembic")
    assert mig.check_graph(tmp_path / "nowhere")


def _cli(*args):
    return subprocess.run([sys.executable, str(SCRIPTS / "check_migrations.py"), *args], capture_output=True, text=True)


def test_the_command_line_exits_non_zero_on_a_broken_history(tmp_path):
    bad = _history(tmp_path, [("a1", None), ("b2", "a1"), ("c3", "a1")])
    r = _cli("graph", "--script-location", str(bad))
    assert r.returncode == 1 and "INVALID" in r.stdout
    assert _cli("graph").returncode == 0


# ── structural drift (needs PostgreSQL) ──────────────────────────────────────

# ── reversibility of the head migration (ordinary head and merge revision) ───

def test_the_plan_for_an_ordinary_head_is_its_one_parent(tmp_path):
    loc = _history(tmp_path, [("a1", None), ("b2", "a1"), ("c3", "b2")])
    plan = mig.reversibility_plan(loc)
    assert plan == {"head": "c3", "parents": ("b2",), "merge": False, "target": "b2", "expected": frozenset({"b2"}),
                    "upgrade_to": "head"}


def test_the_plan_for_a_merge_head_uses_an_explicit_parent_and_expects_both_branches(tmp_path):
    loc = _history(tmp_path, [("a1", None), ("b2", "a1"), ("c3", "a1"), ("d4", ("b2", "c3"))])
    plan = mig.reversibility_plan(loc)
    assert plan["head"] == "d4" and plan["merge"] is True and plan["parents"] == ("b2", "c3")
    assert plan["target"] in ("b2", "c3") and plan["target"] != "-1"
    assert plan["expected"] == frozenset({"b2", "c3"})


def test_a_history_that_cannot_be_planned_is_an_error_not_a_skip(tmp_path):
    with pytest.raises(mig.MigrationCheckError, match="exactly one head"):
        mig.reversibility_plan(_history(tmp_path / "x", [("a1", None), ("b2", "a1"), ("c3", "a1")]))          # two heads
    with pytest.raises(mig.MigrationCheckError, match="no parent"):
        mig.reversibility_plan(_history(tmp_path / "y", [("a1", None)]))                                       # nothing to undo


def test_a_missing_parent_is_the_specific_migration_check_error(tmp_path):
    with pytest.warns(UserWarning), pytest.raises(mig.MigrationCheckError, match="could not be loaded.*zz9"):
        mig.reversibility_plan(_history(tmp_path, [("a1", None), ("b2", "zz9")]))


def test_a_revision_that_lists_one_parent_twice_is_rejected(tmp_path):
    loc = _history(tmp_path, [("a1", None), ("b2", "a1"), ("c3", ("b2", "b2"))])
    with pytest.raises(mig.MigrationCheckError, match="same parent more than once"):
        mig.reversibility_plan(loc)


def test_several_parents_on_a_revision_alembic_does_not_call_a_merge_are_rejected(tmp_path, monkeypatch):
    from alembic.script.revision import Revision
    loc = _history(tmp_path, [("a1", None), ("b2", "a1"), ("c3", "a1"), ("d4", ("b2", "c3"))])
    monkeypatch.setattr(Revision, "is_merge_point", property(lambda self: False))      # the guard is otherwise unreachable
    with pytest.raises(mig.MigrationCheckError, match="does not treat it as a merge"):
        mig.reversibility_plan(loc)


def test_branch_tips_are_planned_for_a_merge_head_only_each_on_its_own_upgrade_target(tmp_path):
    merge = _history(tmp_path / "m", [("a1", None), ("b2", "a1"), ("c3", "a1"), ("d4", ("b2", "c3"))])
    tips = mig.branch_tip_plans(mig.reversibility_plan(merge), merge)
    assert [(t["head"], t["target"], t["upgrade_to"], t["expected"]) for t in tips] == [
        ("b2", "a1", "b2", frozenset({"a1"})), ("c3", "a1", "c3", frozenset({"a1"}))]
    linear = _history(tmp_path / "l", [("a1", None), ("b2", "a1")])
    assert mig.branch_tip_plans(mig.reversibility_plan(linear), linear) == []


def test_the_graph_check_still_rejects_a_broken_merge(tmp_path):
    ok = _history(tmp_path / "ok", [("a1", None), ("b2", "a1"), ("c3", "a1"), ("d4", ("b2", "c3"))])
    assert mig.check_graph(ok) == []                                           # a merge into one head is a valid history
    bad = _history(tmp_path / "bad", [("a1", None), ("b2", "a1"), ("d4", ("b2", "gone"))])
    assert mig.check_graph(bad) != []                                          # a merge with a missing parent is not


class _FakeDb:
    """A database that only knows which revisions it is at and what its schema is, to test the round-trip logic."""
    def __init__(self, plan, ambiguous_minus_one=True, leave_schema_changed=False, stay_down=False, wrong_down=None):
        self.plan, self.at, self.schema, self.calls = plan, {plan["head"]}, {"t": 1}, []
        self.ambiguous, self.change, self.stay_down, self.wrong_down = ambiguous_minus_one, leave_schema_changed, stay_down, wrong_down

    def run(self, *args):
        self.calls.append(args)
        if args == ("downgrade", "-1") and self.plan["merge"] and self.ambiguous:
            raise RuntimeError("Ambiguous walk")
        if args[0] == "downgrade":
            self.at = set(self.wrong_down or self.plan["expected"])
        elif args[0] == "upgrade" and not self.stay_down:
            self.at = {self.plan["head"]}
            if self.change:
                self.schema = {"t": 2}

    def check(self):
        return mig.check_head_reversible(self.plan, self.run, lambda: set(self.at), lambda: dict(self.schema))


LINEAR = {"head": "c3", "parents": ("b2",), "merge": False, "target": "b2", "expected": frozenset({"b2"})}
MERGE = {"head": "d4", "parents": ("b2", "c3"), "merge": True, "target": "b2", "expected": frozenset({"b2", "c3"})}


def test_a_clean_round_trip_passes_for_an_ordinary_head_and_for_a_merge_head():
    for plan in (LINEAR, MERGE):
        db = _FakeDb(plan)
        assert db.check() == []
        assert db.calls == [("downgrade", plan["target"]), ("upgrade", "head")]       # explicit target, never "-1"


def test_a_round_trip_that_ends_in_the_wrong_place_or_with_another_schema_fails():
    assert "expected" in " ".join(_FakeDb(MERGE, wrong_down={"b2"}).check())             # one branch only: not the merge undone
    assert "expected only" in " ".join(_FakeDb(LINEAR, stay_down=True).check())          # upgrade did not return to the head
    assert "schema" in " ".join(_FakeDb(LINEAR, leave_schema_changed=True).check())      # schema differs after the trip


def test_an_alembic_failure_during_the_round_trip_is_reported_not_swallowed():
    def boom(*args):
        raise RuntimeError("alembic exploded")
    problems = mig.check_head_reversible(MERGE, boom, lambda: set(), lambda: {})
    assert problems and "alembic exploded" in problems[0]


def test_the_real_history_has_a_plan_and_never_downgrades_by_minus_one():
    plan = mig.reversibility_plan()
    head, _ = mig._chain()
    assert plan["head"] == head and plan["target"] != "-1" and plan["target"] in plan["parents"]
    assert plan["expected"] == frozenset(plan["parents"]) and plan["merge"] == (len(plan["parents"]) > 1)


class _FakeBranchDb:
    """An empty database that only knows its revision set and schema, for check_branch_tip_reversible."""
    def __init__(self, tip_schema="s", head_schema="s", orphan_after_round_trip=False):
        self.at, self.schema, self.calls = set(), {}, []
        self.tip_schema, self.head_schema, self.orphan = tip_schema, head_schema, orphan_after_round_trip

    def run(self, *args):
        self.calls.append(args)
        if args[0] == "upgrade" and args[1] == "b2":
            self.at, self.schema = {"b2"}, {"tables": self.tip_schema}
        elif args[0] == "downgrade":
            self.at, self.schema = {"a1"}, {"tables": "base"}
        elif args[0] == "upgrade" and args[1] == "d4":
            self.at, self.schema = {"d4"}, {"tables": self.head_schema}

    def check(self, reference):
        plan = {"head": "b2", "parents": ("a1",), "merge": False, "target": "a1", "expected": frozenset({"a1"}), "upgrade_to": "b2"}
        return mig.check_branch_tip_reversible(plan, "d4", reference, self.run, lambda: set(self.at), lambda: dict(self.schema))


def test_a_branch_tip_is_built_round_tripped_and_carried_to_the_head_by_explicit_targets():
    db = _FakeBranchDb()
    assert db.check({"tables": "s"}) == []
    assert db.calls == [("upgrade", "b2"), ("downgrade", "a1"), ("upgrade", "b2"), ("upgrade", "d4")]


def test_a_head_schema_that_depends_on_the_branch_order_is_reported():
    problems = _FakeBranchDb(head_schema="different").check({"tables": "s"})
    assert problems and "differs from a straight upgrade" in problems[0] and "/tables" in problems[0]


def test_a_branch_tip_that_does_not_round_trip_is_reported_before_the_head_is_tried():
    problems = _FakeBranchDb(tip_schema="s").check({"tables": "s"})      # the fake restores "s" only if the tip is rebuilt
    assert problems == []
    db = _FakeBranchDb()
    db.run = lambda *a: (_ for _ in ()).throw(RuntimeError("boom")) if a[0] == "downgrade" else _FakeBranchDb.run(db, *a)
    assert any("boom" in p for p in db.check({"tables": "s"}))


def test_the_fingerprint_diff_names_what_changed_and_is_bounded():
    assert mig.fingerprint_diff({"t": {"a": 1}}, {"t": {"a": 1}}) == []
    assert mig.fingerprint_diff({"t": {"a": 1, "b": 2}}, {"t": {"a": 2}}) == ["/t/a: 1 -> 2", "/t/b: removed"]
    assert len(mig.fingerprint_diff({str(i): 0 for i in range(50)}, {str(i): 1 for i in range(50)}, limit=5)) == 5


def test_a_truncated_fingerprint_diff_says_so_and_a_complete_one_does_not():
    many = ({str(i): 0 for i in range(50)}, {str(i): 1 for i in range(50)})
    cut = mig.fingerprint_diff(*many, limit=5)
    assert len(cut) == 5 and "more differences not shown" in cut[-1] and "5" in cut[-1]
    assert all("not shown" not in d for d in cut[:-1])
    exact = mig.fingerprint_diff({str(i): 0 for i in range(5)}, {str(i): 1 for i in range(5)}, limit=5)
    assert len(exact) == 5 and all("not shown" not in d for d in exact)           # exactly the limit: nothing was cut


PG_ADMIN = os.environ.get("MIGRATION_TEST_ADMIN_URL")


@pytest.mark.skipif(not PG_ADMIN, reason="set MIGRATION_TEST_ADMIN_URL to a PostgreSQL server to run the drift check")
def test_drift_check_reports_a_missing_and_an_extra_column():
    name = f"drift_{uuid.uuid4().hex[:8]}"
    mig._admin_exec(PG_ADMIN, f'CREATE DATABASE "{name}"')
    try:
        url = mig._replace_db(PG_ADMIN, name)
        mig._run_alembic(url, "upgrade", "head")
        assert mig.check_structural_drift(url) == []                     # a freshly migrated database is clean
        mig._admin_exec(url, "ALTER TABLE wings DROP COLUMN code")       # a model column the database lacks
        mig._admin_exec(url, "ALTER TABLE wings ADD COLUMN zz_not_in_model integer")
        problems = mig.check_structural_drift(url)
        assert "add_column: wings.code" in problems, problems
        assert "remove_column: wings.zz_not_in_model" in problems, problems
        assert _cli("drift", "--database-url", url).returncode == 1
    finally:
        mig._admin_exec(PG_ADMIN, f'DROP DATABASE IF EXISTS "{name}"')


# ── test-result checker ──────────────────────────────────────────────────────

def _junit(tmp_path, tests=10, failures=0, errors=0, skipped=0, name="r.xml"):
    p = tmp_path / name
    p.write_text(f'<?xml version="1.0"?><testsuites><testsuite name="pytest" tests="{tests}" failures="{failures}" '
                 f'errors="{errors}" skipped="{skipped}" time="1.5"></testsuite></testsuites>')
    return p


def test_a_clean_report_passes(tmp_path):
    problems, line = res.check(str(_junit(tmp_path)), min_tests=5, max_skipped=0)
    assert problems == [] and "10 tests" in line


def test_a_failure_or_an_error_fails_the_check(tmp_path):
    assert res.check(str(_junit(tmp_path, failures=1)), 1, 0)[0]
    assert res.check(str(_junit(tmp_path, errors=2)), 1, 0)[0]


def test_far_too_few_tests_is_not_a_pass(tmp_path):
    problems, _ = res.check(str(_junit(tmp_path, tests=3)), min_tests=1000, max_skipped=0)
    assert any("only 3 tests ran" in p for p in problems)


def test_too_many_skips_fail(tmp_path):
    assert res.check(str(_junit(tmp_path, skipped=9)), 1, max_skipped=2)[0]


def test_a_missing_empty_or_garbled_report_is_not_a_pass(tmp_path):
    assert res.check(str(tmp_path / "absent.xml"), 1, 0)[0]
    empty = tmp_path / "empty.xml"; empty.write_text("")
    assert res.check(str(empty), 1, 0)[0]
    bad = tmp_path / "bad.xml"; bad.write_text("<testsuites><oops")
    assert res.check(str(bad), 1, 0)[0]
    none = tmp_path / "none.xml"; none.write_text("<testsuites></testsuites>")
    assert res.check(str(none), 1, 0)[0]


def _junit_cases(tmp_path, classnames, name="c.xml"):
    cases = "".join(f'<testcase classname="{c}" name="t{i}"/>' for i, c in enumerate(classnames))
    p = tmp_path / name
    p.write_text(f'<testsuites><testsuite name="pytest" tests="{len(classnames)}" failures="0" errors="0" skipped="0" '
                 f'time="1">{cases}</testsuite></testsuites>')
    return str(p)


def test_a_required_test_package_must_really_be_in_the_run(tmp_path):
    ran = _junit_cases(tmp_path, ["tests.security.test_a"] * 3 + ["tests.billing.test_b"] * 2)
    assert res.check(ran, 1, 0, {"tests.security": 3})[0] == []
    short = res.check(ran, 1, 0, {"tests.security": 4})[0]
    assert any("only 3 tests came from tests.security" in p for p in short), short
    # a package that is simply absent from the run is a failure, not a pass
    assert res.check(_junit_cases(tmp_path, ["tests.billing.test_b"], "d.xml"), 1, 0, {"tests.security": 1})[0]
    # a prefix must match whole package names: tests.security_extra is not tests.security
    assert res.check(_junit_cases(tmp_path, ["tests.security_extra.t"], "e.xml"), 1, 0, {"tests.security": 1})[0]


def test_the_result_checker_command_line_exit_codes(tmp_path):
    ok = subprocess.run([sys.executable, str(SCRIPTS / "check_test_results.py"), str(_junit(tmp_path)), "--min-tests", "5"],
                        capture_output=True, text=True)
    assert ok.returncode == 0 and "passed" in ok.stdout
    bad = subprocess.run([sys.executable, str(SCRIPTS / "check_test_results.py"), str(_junit(tmp_path, failures=1, name="f.xml"))],
                         capture_output=True, text=True)
    assert bad.returncode == 1 and "FAILED" in bad.stdout


needs_pg = pytest.mark.skipif(not PG_ADMIN, reason="set MIGRATION_TEST_ADMIN_URL to a PostgreSQL server to run this check")


# NOTE on the number of PostgreSQL-gated tests: the main backend CI job runs this folder without a PostgreSQL URL and
# allows at most 5 skipped tests in the whole suite (--max-skipped 5), so the PostgreSQL checks below are few tests that
# each run several scenarios (every failing scenario is reported), not one test per scenario.

@contextlib.contextmanager
def scratch_db():
    """A throwaway database on the PostgreSQL server; dropped afterwards."""
    name = f"scratch_{uuid.uuid4().hex[:8]}"
    mig._admin_exec(PG_ADMIN, f'CREATE DATABASE "{name}"')
    try:
        yield mig._replace_db(PG_ADMIN, name)
    finally:
        mig._admin_exec(PG_ADMIN, f'DROP DATABASE IF EXISTS "{name}"')


# ── schema fingerprint: it must notice real changes, and only real changes ───

BASE_DDL = """
CREATE TYPE mood AS ENUM ('sad', 'ok');
CREATE SEQUENCE order_seq START 1 INCREMENT 1;
CREATE TABLE parent (id integer PRIMARY KEY, code text NOT NULL, CONSTRAINT uq_parent_code UNIQUE (code));
CREATE TABLE other (id integer PRIMARY KEY);
CREATE TABLE child (
    id integer NOT NULL, parent_id integer, qty integer DEFAULT 1, feeling mood,
    CONSTRAINT pk_child PRIMARY KEY (id),
    CONSTRAINT fk_child_parent FOREIGN KEY (parent_id) REFERENCES parent (id),
    CONSTRAINT ck_child_qty CHECK (qty > 0));
CREATE INDEX ix_child_parent ON child (parent_id);
CREATE INDEX ix_child_qty ON child (qty);
COMMENT ON TABLE child IS 'first';
"""

CHANGES = {
    "a changed server default": "ALTER TABLE child ALTER COLUMN qty SET DEFAULT 2",
    "a dropped server default": "ALTER TABLE child ALTER COLUMN qty DROP DEFAULT",
    "a foreign key with another ON DELETE": "ALTER TABLE child DROP CONSTRAINT fk_child_parent, ADD CONSTRAINT fk_child_parent "
                                            "FOREIGN KEY (parent_id) REFERENCES parent (id) ON DELETE CASCADE",
    "a foreign key to another table": "ALTER TABLE child DROP CONSTRAINT fk_child_parent, ADD CONSTRAINT fk_child_parent "
                                      "FOREIGN KEY (parent_id) REFERENCES other (id)",
    "a changed check constraint": "ALTER TABLE child DROP CONSTRAINT ck_child_qty, ADD CONSTRAINT ck_child_qty CHECK (qty >= 0)",
    "a changed primary key": "ALTER TABLE child DROP CONSTRAINT pk_child, ADD CONSTRAINT pk_child PRIMARY KEY (id, parent_id)",
    "a dropped unique constraint": "ALTER TABLE parent DROP CONSTRAINT uq_parent_code",
    "a dropped index": "DROP INDEX ix_child_parent",
    "a unique index": "DROP INDEX ix_child_parent; CREATE UNIQUE INDEX ix_child_parent ON child (parent_id)",
    "a partial index": "DROP INDEX ix_child_parent; CREATE INDEX ix_child_parent ON child (parent_id) WHERE qty > 5",
    "a changed column type": "ALTER TABLE child ALTER COLUMN qty TYPE bigint",
    "a changed nullability": "ALTER TABLE parent ALTER COLUMN code DROP NOT NULL",
    "an added enum label": "ALTER TYPE mood ADD VALUE 'happy'",
    "a changed sequence": "ALTER SEQUENCE order_seq INCREMENT BY 5",
    "a changed table comment": "COMMENT ON TABLE child IS 'second'",
    "an added column": "ALTER TABLE child ADD COLUMN extra text",
    "an index in descending order": "DROP INDEX ix_child_qty; CREATE INDEX ix_child_qty ON child (qty DESC)",
    "an index with NULLS FIRST": "DROP INDEX ix_child_qty; CREATE INDEX ix_child_qty ON child (qty NULLS FIRST)",
    "an index with DESC NULLS LAST": "DROP INDEX ix_child_qty; CREATE INDEX ix_child_qty ON child (qty DESC NULLS LAST)",
    "a NOT VALID foreign key": "ALTER TABLE child DROP CONSTRAINT fk_child_parent, ADD CONSTRAINT fk_child_parent "
                               "FOREIGN KEY (parent_id) REFERENCES parent (id) NOT VALID",
    "a NOT VALID check constraint": "ALTER TABLE child DROP CONSTRAINT ck_child_qty, ADD CONSTRAINT ck_child_qty "
                                    "CHECK (qty > 0) NOT VALID",
    "a deferrable unique constraint": "ALTER TABLE parent DROP CONSTRAINT uq_parent_code, ADD CONSTRAINT uq_parent_code "
                                      "UNIQUE (code) DEFERRABLE",
    "an initially deferred unique constraint": "ALTER TABLE parent DROP CONSTRAINT uq_parent_code, ADD CONSTRAINT uq_parent_code "
                                               "UNIQUE (code) DEFERRABLE INITIALLY DEFERRED",
    "a column collation": 'ALTER TABLE parent ALTER COLUMN code TYPE text COLLATE "C"',
    "an added table": "CREATE TABLE extra_table (id integer)",
    "an extra enum type": "CREATE TYPE leftover AS ENUM ('x')",
}


@needs_pg
def test_the_fingerprint_is_stable_and_detects_each_kind_of_schema_change():
    with scratch_db() as url:
        mig._admin_exec(url, BASE_DDL)
        first = mig._schema_fingerprint(url)
        assert mig._schema_fingerprint(url) == first                        # deterministic
        mig._admin_exec(url, "CREATE TABLE alembic_version (version_num varchar(32) NOT NULL); "
                             "INSERT INTO alembic_version VALUES ('abc')")
        assert mig._schema_fingerprint(url) == first                        # bookkeeping is not schema
        assert set(first) == {"parent", "other", "child", "__enums__", "__sequences__"}
        assert first["child"]["columns"] and first["child"]["foreign_keys"] and first["child"]["checks"]
        assert first["__enums__"] == [("mood", ("sad", "ok"))] and first["__sequences__"][0][0] == "order_seq"
        mig._admin_exec(url, "DROP TABLE alembic_version")
        undetected, wrong_base = [], []
        for change, sql in CHANGES.items():
            mig._admin_exec(url, "DROP SCHEMA public CASCADE; CREATE SCHEMA public; " + BASE_DDL)
            before = mig._schema_fingerprint(url)
            if before != first:
                wrong_base.append(change)                                   # the rebuilt base must fingerprint the same
            mig._admin_exec(url, sql)
            if not mig.fingerprint_diff(before, mig._schema_fingerprint(url)):
                undetected.append(change)
        # the documented scope: only the intended (current) schema is covered, so these must NOT register
        mig._admin_exec(url, "DROP SCHEMA public CASCADE; CREATE SCHEMA public; " + BASE_DDL)
        before = mig._schema_fingerprint(url)
        mig._admin_exec(url, "CREATE SCHEMA other_schema; CREATE TABLE other_schema.t (id integer); "
                             "CREATE TYPE other_schema.e AS ENUM ('a'); CREATE VIEW v AS SELECT 1 AS x")
        assert mig.fingerprint_diff(before, mig._schema_fingerprint(url)) == [], "outside the documented scope, yet noticed"
        mig._admin_exec(url, "DROP SCHEMA other_schema CASCADE; DROP VIEW v")
        assert not wrong_base, f"rebuilding the base schema changed its fingerprint (non-deterministic): {wrong_base}"
        assert not undetected, f"schema changes the fingerprint did not notice: {undetected}"


# ── the real migration history, on PostgreSQL ────────────────────────────────

@needs_pg
def test_the_real_history_round_trips_on_postgres_and_run_full_fails_when_it_cannot_be_planned(monkeypatch, capsys):
    with scratch_db() as url:
        mig._run_alembic(url, "upgrade", "head")
        plan = mig.reversibility_plan()
        reference = mig._schema_fingerprint(url)
        run, cur, fp = (lambda *a: mig._run_alembic(url, *a)), (lambda: mig._current_set(url)), (lambda: mig._schema_fingerprint(url))
        problems = mig.check_head_reversible(plan, run, cur, fp)             # the head (a merge today, or an ordinary migration)
        assert problems == [], problems
        assert mig._current_set(url) == frozenset({plan["head"]})
        for tip in mig.branch_tip_plans(plan):                              # empty for an ordinary head
            with scratch_db() as tip_url:
                tip_problems = mig.check_branch_tip_reversible(
                    tip, plan["head"], reference, lambda *a: mig._run_alembic(tip_url, *a),
                    lambda: mig._current_set(tip_url), lambda: mig._schema_fingerprint(tip_url))
                assert tip_problems == [], tip_problems

    def no_plan(*args, **kwargs):
        raise mig.MigrationCheckError("no plan for this test")
    monkeypatch.setattr(mig, "reversibility_plan", no_plan)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0)); port = sock.getsockname()[1]
    assert mig.run_full(PG_ADMIN, port=port) == 1                             # the plan failure fails the whole check
    out = capsys.readouterr().out
    assert "FAIL: reversibility: no plan for this test" in out and "MIGRATION CHECKS FAILED" in out
    assert "=== 4. earlier revision -> head" in out and "=== 5. /health/ready" in out        # the other steps still ran
    monkeypatch.undo()

    # the real merge revision and its two branch tips, found and exercised by name, so this cannot pass vacuously (it
    # keeps working when later migrations are added above the merge)
    merge_rev, tip_revs = "543684aef60c", {"a1d7c3e9b5f2", "e8a0c2d4f6b5"}
    merge_plan = mig.revision_plan(merge_rev, merge_rev)
    assert merge_plan["merge"] and set(merge_plan["parents"]) == tip_revs
    tips = mig.branch_tip_plans(merge_plan)
    assert {t["head"] for t in tips} == tip_revs and len(tips) == 2
    with scratch_db() as url:
        mig._run_alembic(url, "upgrade", merge_rev)
        calls = []
        def traced(db_url):
            def run(*a):
                calls.append((db_url, a))
                return mig._run_alembic(db_url, *a)
            return run
        assert mig.check_head_reversible(merge_plan, traced(url), lambda: mig._current_set(url),
                                         lambda: mig._schema_fingerprint(url)) == []
        reference = mig._schema_fingerprint(url)
        for tip in tips:
            with scratch_db() as tip_url:
                calls.clear()
                assert mig.check_branch_tip_reversible(
                    tip, merge_rev, reference, traced(tip_url), lambda: mig._current_set(tip_url),
                    lambda: mig._schema_fingerprint(tip_url)) == []
                ran = [a for _, a in calls]
                assert ran[0] == ("upgrade", tip["head"]) and ("downgrade", tip["target"]) in ran      # its own downgrade ran
                assert ran.count(("upgrade", tip["head"])) == 2 and ran[-1] == ("upgrade", merge_rev)
                assert mig._current_set(tip_url) == frozenset({merge_rev})

    # a normal run_full exercises step 3b for every branch tip of a merge head, on databases of their own
    def free_port():
        with socket.socket() as sk:
            sk.bind(("127.0.0.1", 0)); return sk.getsockname()[1]
    head_plan = mig.reversibility_plan()
    assert mig.run_full(PG_ADMIN, port=free_port()) == 0
    out = capsys.readouterr().out
    assert "MIGRATION CHECKS PASSED" in out and "FAIL" not in out
    if head_plan["merge"]:
        assert "=== 3b. each branch tip's own migration is reversible" in out and "SKIPPED" not in out
        for tip in mig.branch_tip_plans(head_plan):
            assert f"ok: {tip['head']} -> {sorted(tip['expected'])} -> {tip['head']} -> {head_plan['head']};" in out, out
    else:
        assert "=== 3b." not in out

    # when step 3 fails: 3b is skipped with an explanation, the database is restored, step 5 still answers properly, and
    # the only failure reported is the real one (no cascade)
    def broken_round_trip(plan, run, current, fingerprint):
        run("downgrade", plan["target"])                       # really leaves the database downgraded
        return ["forced failure for this test"]
    monkeypatch.setattr(mig, "check_head_reversible", broken_round_trip)
    assert mig.run_full(PG_ADMIN, port=free_port()) == 1
    out = capsys.readouterr().out
    assert out.count("FAIL:") == 1 and "FAIL: reversibility: forced failure for this test" in out
    assert "restored to" in out and "NOT restored" not in out
    assert "database at head -> HTTP 200" in out and "one revision behind -> HTTP 503" in out
    if head_plan["merge"]:
        assert "=== 3b." in out and "SKIPPED: step 3 failed" in out and "ok: a1d7c3e9b5f2" not in out


# ── real Alembic on a small synthetic history: linear, merge, and a broken downgrade ──

ENV_PY = """
from alembic import context
from sqlalchemy import create_engine, pool
url = context.config.get_main_option("sqlalchemy.url")
engine = create_engine(url, poolclass=pool.NullPool)       # no connection outlives a command
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=None)
    with context.begin_transaction():
        context.run_migrations()
"""


def _real_history(tmp_path, steps):
    """steps: (revision, down_revision, upgrade_sql, downgrade_sql). Returns the script_location."""
    loc = tmp_path / "alembic"
    (loc / "versions").mkdir(parents=True)
    (loc / "env.py").write_text(ENV_PY)
    (loc / "script.py.mako").write_text("")
    for rev, down, up, dn in steps:
        (loc / "versions" / f"{rev}_m.py").write_text(textwrap.dedent(f'''
            from alembic import op
            revision = {rev!r}
            down_revision = {down!r}
            branch_labels = None
            depends_on = None
            def upgrade(): op.execute({up!r})
            def downgrade(): op.execute({dn!r})
        '''))
    return loc


class _RealAlembic:
    def __init__(self, loc, url):
        from alembic.config import Config
        self.cfg = Config()
        self.cfg.set_main_option("script_location", str(loc))
        self.cfg.set_main_option("sqlalchemy.url", url)
        self.url = url

    def run(self, *args):
        from alembic import command
        getattr(command, args[0])(self.cfg, *args[1:])

    def current(self):
        import sqlalchemy as sa
        from alembic.migration import MigrationContext
        engine = sa.create_engine(self.url)
        try:
            with engine.connect() as c:
                return set(MigrationContext.configure(c).get_current_heads())
        finally:
            engine.dispose()

    def fingerprint(self):
        return mig._schema_fingerprint(self.url)


BASE = [("a1", None, "CREATE TABLE base (id integer PRIMARY KEY)", "DROP TABLE base")]
ADD_Z = ("b2", "a1", "ALTER TABLE base ADD COLUMN IF NOT EXISTS z integer DEFAULT 1", "ALTER TABLE base DROP COLUMN z")
ADD_Y = ("c3", "a1", "CREATE TABLE y (id integer PRIMARY KEY, base_id integer REFERENCES base (id))", "DROP TABLE y")


@needs_pg
def test_real_alembic_round_trips_linear_and_merge_histories_and_catches_a_broken_downgrade(tmp_path):
    # 1. a linear history: the ordinary head's own downgrade, on a real database
    with scratch_db() as url:
        loc = _real_history(tmp_path / "linear", BASE + [ADD_Z])
        db = _RealAlembic(loc, url)
        plan = mig.reversibility_plan(loc)
        assert plan["merge"] is False and plan["target"] == "a1"
        db.run("upgrade", "head")
        assert mig.check_head_reversible(plan, db.run, db.current, db.fingerprint) == []
        assert db.current() == {"b2"}

    # 2. a merge history: the merge step, then each branch tip on its own database
    merge_steps = BASE + [ADD_Z, ADD_Y, ("d4", ("b2", "c3"), "SELECT 1", "SELECT 1")]
    with scratch_db() as url:
        loc = _real_history(tmp_path / "merge", merge_steps)
        plan = mig.reversibility_plan(loc)
        assert plan["merge"] and plan["expected"] == frozenset({"b2", "c3"})
        main = _RealAlembic(loc, url)
        main.run("upgrade", "head")
        assert mig.check_head_reversible(plan, main.run, main.current, main.fingerprint) == []
        reference = main.fingerprint()
        tips = mig.branch_tip_plans(plan, loc)
        assert [t["head"] for t in tips] == ["b2", "c3"]
        for tip in tips:
            with scratch_db() as tip_url:
                db = _RealAlembic(loc, tip_url)
                assert mig.check_branch_tip_reversible(tip, "d4", reference, db.run, db.current, db.fingerprint) == []
                assert db.current() == {"d4"}

    # 3. a branch whose downgrade does not undo its upgrade is caught, though the merge step itself is fine
    broken = ("b2", "a1", "ALTER TABLE base ADD COLUMN IF NOT EXISTS z integer DEFAULT 1",
              "ALTER TABLE base ALTER COLUMN z SET DEFAULT 2")                  # leaves the column, with another default
    with scratch_db() as url:
        loc = _real_history(tmp_path / "broken", BASE + [broken, ADD_Y, ("d4", ("b2", "c3"), "SELECT 1", "SELECT 1")])
        plan = mig.reversibility_plan(loc)
        main = _RealAlembic(loc, url)
        main.run("upgrade", "head")
        assert mig.check_head_reversible(plan, main.run, main.current, main.fingerprint) == []
        reference = main.fingerprint()
        tip = next(t for t in mig.branch_tip_plans(plan, loc) if t["head"] == "b2")
        with scratch_db() as tip_url:
            db = _RealAlembic(loc, tip_url)
            problems = mig.check_branch_tip_reversible(tip, "d4", reference, db.run, db.current, db.fingerprint)
            assert problems and "differs from the schema before" in problems[0] and "base" in problems[0], problems
