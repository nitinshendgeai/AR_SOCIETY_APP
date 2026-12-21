#!/usr/bin/env python3
"""Migration checks used by CI (and runnable locally).

    python scripts/ci/check_migrations.py graph [--script-location DIR]
        No database needed. Fails on: several heads, a missing parent, a duplicate revision id, a revision no chain
        from the head reaches, or a migration file Alembic did not load.

    python scripts/ci/check_migrations.py drift --database-url URL
        A database already migrated to head. Fails if the models define a table or column the database lacks (a model
        change shipped without a migration) or the database has a table or column no model defines. Types, server
        defaults, indexes and constraints are NOT compared: they differ widely today (see docs/audit/PHASE_2_CI_AUDIT.md).

    python scripts/ci/check_migrations.py full --admin-url URL
        Needs a PostgreSQL server (any database on it; throwaway databases are created and dropped):
          1. the graph check;
          2. an EMPTY database upgraded to head, `current` equals head, no structural drift;
          3. the head migration downgraded to its parent and upgraded again (a head with two parents, i.e. a merge
             revision, is downgraded to an explicit parent and must leave exactly its parents as the database's heads;
             `downgrade -1` is ambiguous there); the schema must be identical after the round trip;
          3b. for a merge head only: each parent (branch tip) is tested on its own empty database: upgraded to just that
             tip, its real downgrade and upgrade round-tripped, then upgraded to the head, where the schema must equal
             the schema of a database upgraded straight to the head;
          4. an EMPTY database upgraded to an earlier revision, then to head;
          5. the app started against a head database answers /health/ready 200, and against a database one revision
             behind answers 503.
        Never point this at a database that holds data you care about. CI uses a disposable service container.

Exit code 0 = every check passed; 1 = a check failed (the reason is printed); 2 = usage / environment error.
"""
import argparse
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_SCRIPT_LOCATION = BACKEND_DIR / "alembic"

STRUCTURAL = ("add_table", "remove_table", "add_column", "remove_column")


# ── graph ────────────────────────────────────────────────────────────────────

def _parse_revision_files(versions_dir: Path):
    """(revision, down_revisions, filename) for every migration file, read from the source text."""
    out = []
    rev_re = re.compile(r"^revision\s*(?::\s*[^=]+)?=\s*['\"]([^'\"]+)['\"]", re.M)
    down_re = re.compile(r"^down_revision\s*(?::\s*[^=]+)?=\s*(.+)$", re.M)
    for path in sorted(versions_dir.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        m = rev_re.search(text)
        if not m:
            continue                                         # __init__.py or a helper, not a migration
        d = down_re.search(text)
        downs = re.findall(r"['\"]([^'\"]+)['\"]", d.group(1)) if d else []
        out.append((m.group(1), downs, path.name))
    return out


def check_graph(script_location: Path = DEFAULT_SCRIPT_LOCATION):
    """Return a list of problems (empty list = the migration history is sound)."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    problems = []
    versions = Path(script_location) / "versions"
    if not versions.is_dir():
        return [f"no versions directory at {versions}"]
    files = _parse_revision_files(versions)
    if not files:
        return [f"no migration files found in {versions}"]

    ids = [r for r, _, _ in files]
    for rid in sorted({r for r in ids if ids.count(r) > 1}):
        problems.append(f"revision id {rid} is used by more than one file: "
                        f"{[f for r, _, f in files if r == rid]}")
    known = set(ids)
    for rid, downs, fname in files:
        for parent in downs:
            if parent not in known:
                problems.append(f"{fname}: parent revision {parent} does not exist")

    cfg = Config()
    cfg.set_main_option("script_location", str(script_location))
    try:
        script = ScriptDirectory.from_config(cfg)
        heads = script.get_heads()
        if len(heads) != 1:
            problems.append(f"expected exactly one head, found {len(heads)}: {sorted(heads)}")
        reachable = {r.revision for r in script.walk_revisions()} if len(heads) >= 1 else set()
        unreachable = known - reachable
        if unreachable and len(heads) == 1:
            problems.append(f"revisions not reachable from the head: {sorted(unreachable)}")
        if len(reachable) != len(known) and len(heads) == 1 and not unreachable:
            problems.append(f"Alembic loaded {len(reachable)} revisions but {len(known)} migration files exist")
    except Exception as exc:                                  # Alembic's own errors on a broken graph
        problems.append(f"Alembic could not load the history: {exc}")
    return problems


# ── drift ────────────────────────────────────────────────────────────────────

def check_structural_drift(database_url: str):
    """Tables and columns the models and the database disagree on. Returns a list of problems."""
    os.environ["DATABASE_URL"] = database_url
    # Append, never insert first: backend/alembic (the migrations folder) would shadow the installed alembic library.
    if str(BACKEND_DIR) not in sys.path:
        sys.path.append(str(BACKEND_DIR))
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from sqlalchemy import create_engine
    import app.models  # noqa: F401  (registers every model on Base.metadata)
    from app.db.base import Base

    engine = create_engine(database_url)
    try:
        with engine.connect() as conn:
            ctx = MigrationContext.configure(conn, opts={"compare_type": False, "compare_server_default": False})
            diffs = compare_metadata(ctx, Base.metadata)
    finally:
        engine.dispose()

    def flat(items):
        for d in items:
            if isinstance(d, list):
                yield from flat(d)
            else:
                yield d

    problems = []
    for d in flat(diffs):
        kind = d[0]
        if kind not in STRUCTURAL:
            continue
        if kind in ("add_table", "remove_table"):
            problems.append(f"{kind}: {d[1].name}")
        else:
            problems.append(f"{kind}: {d[2]}.{d[3].name}")
    return problems


# ── database helpers (PostgreSQL) ────────────────────────────────────────────

def _replace_db(url: str, name: str) -> str:
    return re.sub(r"(/)([^/?]+)(\?.*)?$", lambda m: f"/{name}{m.group(3) or ''}", url)


def _admin_exec(admin_url: str, sql: str):
    import psycopg2
    conn = psycopg2.connect(admin_url)
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
    finally:
        conn.close()


def _run_alembic(db_url: str, *args: str, check=True):
    env = dict(os.environ, DATABASE_URL=db_url, SECRET_KEY=os.environ.get("SECRET_KEY", "ci-migration-check-secret-key-0123456789"),
               SCHEDULER_ENABLED="false", APP_ENV="test")
    # The `alembic` console script, as the repo documents: `python -m alembic` run from backend/ would import the
    # migrations folder (also named alembic) instead of the library.
    exe = Path(sys.executable).parent / "alembic"
    cmd = [str(exe)] if exe.exists() else [sys.executable, "-I", "-m", "alembic"]
    proc = subprocess.run([*cmd, *args], cwd=BACKEND_DIR, env=env, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise RuntimeError(f"alembic {' '.join(args)} failed (exit {proc.returncode}):\n{proc.stdout[-1500:]}\n{proc.stderr[-1500:]}")
    return proc


def _current(db_url: str) -> str:
    out = _run_alembic(db_url, "current").stdout + _run_alembic(db_url, "current").stderr
    m = re.findall(r"^([0-9a-f]{6,})", out, re.M)
    return m[-1] if m else ""


def _current_set(db_url: str) -> frozenset:
    """Every revision the database is at. One after a linear history; several while the branches of a merge are unmerged.
    Only words that are real revision ids count, so log lines are never mistaken for one."""
    proc = _run_alembic(db_url, "current")
    known = set(_chain()[1])
    return frozenset(w for w in re.findall(r"^(\S+)", proc.stdout + proc.stderr, re.M) if w in known)


def _schema_fingerprint(db_url: str) -> dict:
    """The schema as PostgreSQL reports it, for a before/after comparison (read-only).

    Compared, per table: columns (name, type, nullability, server default, identity, generated expression, comment),
    primary key, foreign keys (columns, target, ON DELETE / ON UPDATE / deferrable options), check constraints (name and
    expression), unique constraints, indexes (columns, expressions, uniqueness, partial predicate, method, INCLUDE
    columns, sort order and NULLS FIRST/LAST per column) and the table comment. Also per table, straight from
    pg_constraint: for every constraint its type, whether it is validated (NOT VALID) and whether it is deferrable and
    initially deferred (so NOT VALID foreign keys and checks and DEFERRABLE unique constraints are seen), and every
    column with an explicit collation. For the database: enum types with their labels in order, and sequences with their
    parameters (not their current value, which changes with use).

    Scope: ONLY the intended schema, the connection's current schema (`public` on a normal database), is covered. Tables,
    types and sequences in any other schema are not looked at.

    Left out on purpose: alembic_version (the round trip changes it deliberately); the physical order of columns
    (dropping and re-adding a column legitimately moves it); views, functions, triggers, domains, extensions, ownership
    and grants, and every other schema (this project's migrations do not manage them; add them here if that changes). An object the inspector
    cannot read raises: nothing is skipped silently."""
    import sqlalchemy as sa
    engine = sa.create_engine(db_url)
    try:
        if engine.dialect.name != "postgresql":
            raise MigrationCheckError(f"the schema fingerprint is written for PostgreSQL, not {engine.dialect.name}")
        insp = sa.inspect(engine)
        rep = lambda x: repr(sorted(x.items())) if isinstance(x, dict) else repr(x)          # noqa: E731
        out = {}
        for t in sorted(insp.get_table_names()):
            if t == "alembic_version":
                continue
            pk = insp.get_pk_constraint(t)
            out[t] = {
                "columns": sorted((c["name"], str(c["type"]), bool(c["nullable"]), c.get("default"), rep(c.get("identity")),
                                   rep(c.get("computed")), c.get("comment")) for c in insp.get_columns(t)),
                "primary_key": (pk.get("name"), tuple(pk.get("constrained_columns") or ())),
                "foreign_keys": sorted((f.get("name"), tuple(f["constrained_columns"]), f.get("referred_schema"),
                                        f["referred_table"], tuple(f["referred_columns"]), rep(f.get("options")))
                                       for f in insp.get_foreign_keys(t)),
                "checks": sorted((c.get("name"), c["sqltext"]) for c in insp.get_check_constraints(t)),
                "uniques": sorted((u.get("name"), tuple(u["column_names"]), rep(u.get("dialect_options")))
                                  for u in insp.get_unique_constraints(t)),
                "indexes": sorted((i["name"], tuple(str(c) for c in i["column_names"]), bool(i["unique"]),
                                   tuple(i.get("expressions") or ()), rep(i.get("dialect_options")),
                                   tuple(i.get("include_columns") or ()), rep(i.get("column_sorting")))
                                  for i in insp.get_indexes(t)),
                "comment": (insp.get_table_comment(t) or {}).get("text"),
            }
        with engine.connect() as conn:
            flags = conn.execute(sa.text(
                "select c.relname, con.conname, con.contype::text, con.convalidated, con.condeferrable, con.condeferred "
                "from pg_constraint con join pg_class c on c.oid = con.conrelid "
                "join pg_namespace n on n.oid = c.relnamespace "
                "where n.nspname = current_schema() and c.relkind in ('r', 'p')")).fetchall()
            collations = conn.execute(sa.text(
                "select c.relname, a.attname, coll.collname from pg_attribute a "
                "join pg_class c on c.oid = a.attrelid join pg_namespace n on n.oid = c.relnamespace "
                "join pg_type ty on ty.oid = a.atttypid join pg_collation coll on coll.oid = a.attcollation "
                "where n.nspname = current_schema() and c.relkind in ('r', 'p') and a.attnum > 0 "
                "and not a.attisdropped and a.attcollation <> ty.typcollation")).fetchall()
        for t in out:
            out[t]["constraint_flags"] = sorted((r[1], r[2], bool(r[3]), bool(r[4]), bool(r[5])) for r in flags if r[0] == t)
            out[t]["collations"] = sorted((r[1], r[2]) for r in collations if r[0] == t)
        out["__enums__"] = sorted((e["name"], tuple(e["labels"])) for e in insp.get_enums())
        with engine.connect() as conn:
            out["__sequences__"] = sorted(tuple(map(str, r)) for r in conn.execute(sa.text(
                "select sequencename, data_type::text, start_value, min_value, max_value, increment_by, cycle, cache_size "
                "from pg_sequences where schemaname = current_schema()")))
        return out
    finally:
        engine.dispose()


def fingerprint_diff(before, after, path="", limit=12) -> list:
    """Readable differences between two fingerprints (or any nested dicts/lists), at most `limit` entries. When there are
    more differences than fit, the last entry says so, so a truncated report is never mistaken for the whole difference."""
    diffs = []

    def walk(a, b, where):
        if len(diffs) > limit or a == b:
            return
        if isinstance(a, dict) and isinstance(b, dict):
            for k in sorted(set(a) | set(b), key=str):
                if k not in a:
                    diffs.append(f"{where}/{k}: added")
                elif k not in b:
                    diffs.append(f"{where}/{k}: removed")
                else:
                    walk(a[k], b[k], f"{where}/{k}")
        else:
            diffs.append(f"{where}: {str(a)[:120]} -> {str(b)[:120]}")

    walk(before, after, path)
    if len(diffs) > limit:
        diffs = diffs[:max(limit - 1, 0)] + [f"... more differences not shown (the report is limited to {limit} entries)"]
    return diffs


class MigrationCheckError(Exception):
    """The migration history cannot be checked as it stands; the message says why."""


def revision_plan(revision: str, upgrade_to: str, script_location: Path = DEFAULT_SCRIPT_LOCATION) -> dict:
    """How to test that `revision` can be undone and redone, from Alembic's own revision metadata.

    {head, parents, merge, target, expected, upgrade_to}: `head` is the revision under test; `target` is the explicit
    revision to downgrade to (never `-1`, which Alembic refuses at a merge revision: "Ambiguous walk"); `expected` is
    the set of revisions the database must be at then: the one parent of an ordinary revision, or all the parents of a
    merge revision (its branches are separate heads again); `upgrade_to` is what to upgrade to afterwards ("head" for
    the real head, the revision itself for a branch tip tested on its own database).
    Raises MigrationCheckError if the history cannot be loaded or the revision cannot be tested."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    try:
        cfg = Config()
        cfg.set_main_option("script_location", str(script_location))
        script = ScriptDirectory.from_config(cfg)
        heads = script.get_heads()
        if revision == "head":
            if len(heads) != 1:
                raise MigrationCheckError(f"expected exactly one head, found {len(heads)}: {sorted(heads)}")
            revision = heads[0]
        rev = script.get_revision(revision)
        if rev is None:
            raise MigrationCheckError(f"revision {revision} does not exist")
        down = rev.down_revision
        parents = tuple(down) if isinstance(down, (tuple, list)) else ((down,) if down else ())
        for p in parents:
            if script.get_revision(p) is None:
                raise MigrationCheckError(f"the parent {p} of {revision} does not exist")
    except MigrationCheckError:
        raise
    except Exception as exc:  # noqa: BLE001 — Alembic raises KeyError / CommandError for a broken history
        raise MigrationCheckError(f"the migration history could not be loaded: {type(exc).__name__}: {exc}") from exc
    if not parents:
        raise MigrationCheckError(f"{revision} has no parent, so there is nothing to downgrade to")
    if len(set(parents)) != len(parents):
        raise MigrationCheckError(f"{revision} lists the same parent more than once: {list(parents)}")
    if (len(parents) > 1) != bool(rev.is_merge_point):
        raise MigrationCheckError(f"{revision} lists {len(parents)} parents but Alembic "
                                  f"{'does' if rev.is_merge_point else 'does not'} treat it as a merge")
    return {"head": revision, "parents": parents, "merge": len(parents) > 1, "target": parents[0],
            "expected": frozenset(parents), "upgrade_to": upgrade_to}


def reversibility_plan(script_location: Path = DEFAULT_SCRIPT_LOCATION) -> dict:
    """The plan for the history's single head (see revision_plan)."""
    return revision_plan("head", "head", script_location)


def branch_tip_plans(plan: dict, script_location: Path = DEFAULT_SCRIPT_LOCATION) -> list:
    """For a merge head, one plan per parent: each branch tip's own migration, tested on its own database (upgraded to
    just that tip), because with two heads in one database a downgrade of one tip must not be assumed to leave the other
    alone. Empty for an ordinary head, whose own downgrade the main round trip already exercises."""
    return [revision_plan(p, p, script_location) for p in plan["parents"]] if plan["merge"] else []


def check_head_reversible(plan: dict, run, current, fingerprint) -> list:
    """Downgrade `plan["head"]` to `plan["target"]`, check the database is where `plan["expected"]` says, upgrade to
    `plan["upgrade_to"]`, check it is back at `plan["head"]` alone and that the schema is exactly what it was. Returns
    the problems (empty = reversible). `run(*alembic_args)`, `current()` (a set of revisions) and `fingerprint()` are
    passed in so the logic is testable without a database. Anything unexpected is a problem, never a skip."""
    problems = []
    try:
        before = fingerprint()
        run("downgrade", plan["target"])
        down_state = frozenset(current())
        if down_state != plan["expected"]:
            problems.append(f"after downgrading {plan['head']} to {plan['target']} the database is at {sorted(down_state)}, "
                            f"expected {sorted(plan['expected'])}")
            return problems
        run("upgrade", plan.get("upgrade_to", "head"))
        up_state = frozenset(current())
        if up_state != frozenset({plan["head"]}):
            problems.append(f"upgrade after the downgrade ended at {sorted(up_state)}, expected only {plan['head']}")
            return problems
        after = fingerprint()
        if after != before:
            problems.append("the schema after downgrade and upgrade differs from the schema before: "
                            + "; ".join(fingerprint_diff(before, after)))
    except Exception as exc:  # noqa: BLE001 — reported as a failed check, never hidden
        problems.append(f"reversibility could not be checked: {exc}")
    return problems


def check_branch_tip_reversible(plan: dict, final_head: str, reference, run, current, fingerprint) -> list:
    """On an EMPTY database: upgrade to the branch tip `plan["head"]` alone, round-trip its own downgrade (as
    check_head_reversible), then upgrade to `final_head` and check the schema equals `reference`, the schema of a
    database upgraded straight to the head. So the real downgrade of every branch tip is exercised, and the schema does
    not depend on the order the branches were applied in."""
    problems = []
    try:
        run("upgrade", plan["head"])
        state = frozenset(current())
        if state != frozenset({plan["head"]}):
            return [f"upgrading an empty database to {plan['head']} left it at {sorted(state)}"]
    except Exception as exc:  # noqa: BLE001
        return [f"branch tip {plan['head']} could not be built: {exc}"]
    problems += check_head_reversible(plan, run, current, fingerprint)
    if problems:
        return problems
    try:
        run("upgrade", final_head)
        state = frozenset(current())
        if state != frozenset({final_head}):
            return [f"from branch tip {plan['head']}, upgrade to {final_head} ended at {sorted(state)}"]
        diff = fingerprint_diff(reference, fingerprint())
        if diff:
            problems.append(f"the schema reached through branch tip {plan['head']} differs from a straight upgrade: "
                            + "; ".join(diff))
    except Exception as exc:  # noqa: BLE001
        problems.append(f"from branch tip {plan['head']}, the upgrade to {final_head} failed: {exc}")
    return problems


def _chain(script_location: Path = DEFAULT_SCRIPT_LOCATION):
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    cfg = Config()
    cfg.set_main_option("script_location", str(script_location))
    script = ScriptDirectory.from_config(cfg)
    return script.get_current_head(), [r.revision for r in script.walk_revisions()]   # head first


def _readiness(db_url: str, port: int):
    """(http status, body) of /health/ready from the app started against db_url."""
    env = dict(os.environ, DATABASE_URL=db_url, SECRET_KEY="ci-migration-check-secret-key-0123456789",
               SCHEDULER_ENABLED="false", APP_ENV="test", RUN_MIGRATIONS="false")
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"],
                            cwd=BACKEND_DIR, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        url = f"http://127.0.0.1:{port}/health/ready"
        deadline = time.time() + 60
        while time.time() < deadline:
            if proc.poll() is not None:
                raise RuntimeError("the app exited before it could answer /health/ready")
            try:
                with urllib.request.urlopen(url, timeout=3) as r:
                    return r.status, r.read().decode()
            except urllib.error.HTTPError as e:
                return e.code, e.read().decode()
            except (urllib.error.URLError, ConnectionError, OSError):
                time.sleep(1)
        raise RuntimeError("the app did not answer /health/ready within 60 s")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


# ── full ─────────────────────────────────────────────────────────────────────

def run_full(admin_url: str, port: int = 8765) -> int:
    failures = []
    suffix = uuid.uuid4().hex[:8]
    names = {"fresh": f"mig_fresh_{suffix}", "upgrade": f"mig_upgrade_{suffix}"}

    def step(title):
        print(f"\n=== {title}", flush=True)

    def fail(msg):
        failures.append(msg)
        print(f"FAIL: {msg}", flush=True)

    step("1. migration graph")
    probs = check_graph()
    for p in probs:
        fail(f"graph: {p}")
    if not probs:
        print("ok: one head, no missing parent, no duplicate id, every revision reachable")

    head, chain = _chain()
    try:
        for n in names.values():
            _admin_exec(admin_url, f'CREATE DATABASE "{n}"')
        fresh = _replace_db(admin_url, names["fresh"])
        older = _replace_db(admin_url, names["upgrade"])

        step("2. empty database -> head")
        t0 = time.time()
        _run_alembic(fresh, "upgrade", "head")
        cur = _current(fresh)
        print(f"upgraded 0 -> {cur} in {time.time() - t0:.1f}s")
        if cur != head:
            fail(f"after upgrade head the database is at {cur!r}, expected {head!r}")
        drift = check_structural_drift(fresh)
        for d in drift:
            fail(f"structural drift: {d}")
        if not drift:
            print("ok: models and migrated schema agree on every table and column")

        step("3. head migration is reversible")
        fresh_at_head = True          # is `fresh` known to be at the head again? (step 5 needs that)
        step3_clean = False           # did step 3 pass? (step 3b compares against a schema step 3 proved intact)
        try:
            plan = reversibility_plan()
        except MigrationCheckError as exc:
            plan = None
            fail(f"reversibility: {exc}")
        if plan:
            kind = f"merge of {', '.join(plan['parents'])}" if plan["merge"] else f"child of {plan['parents'][0]}"
            problems = check_head_reversible(plan, lambda *a: _run_alembic(fresh, *a), lambda: _current_set(fresh),
                                             lambda: _schema_fingerprint(fresh))
            for pr in problems:
                fail(f"reversibility: {pr}")
            if not problems:
                step3_clean = True
                print(f"ok: {head} ({kind}) -> {sorted(plan['expected'])} -> {head}, schema identical")
            else:
                # the round trip may have left `fresh` downgraded: put it back at the head so later steps test what they
                # say they test, or say plainly that they cannot
                try:
                    _run_alembic(fresh, "upgrade", "head")
                    fresh_at_head = _current_set(fresh) == frozenset({head})
                except Exception as exc:  # noqa: BLE001
                    fresh_at_head = False
                    print(f"could not restore the database to {head}: {exc}")
                print(f"note: step 3 failed; the database was {'restored to' if fresh_at_head else 'NOT restored to'} {head}")

            if plan["merge"] and not step3_clean:
                step("3b. each branch tip's own migration is reversible (one empty database per tip)")
                print("SKIPPED: step 3 failed, so the reference schema is not trustworthy; fix step 3 first "
                      "(this is not a pass: the run is already failed)")
            if plan["merge"] and step3_clean:
                step("3b. each branch tip's own migration is reversible (one empty database per tip)")
                reference = _schema_fingerprint(fresh)       # a database upgraded straight to the head
                try:
                    tips = branch_tip_plans(plan)
                except MigrationCheckError as exc:
                    tips = []
                    fail(f"branch tips: {exc}")
                for i, tip in enumerate(tips):
                    names[f"tip{i}"] = f"mig_tip{i}_{suffix}"
                    _admin_exec(admin_url, f'CREATE DATABASE "{names[f"tip{i}"]}"')
                    tip_url = _replace_db(admin_url, names[f"tip{i}"])
                    tip_problems = check_branch_tip_reversible(
                        tip, head, reference, lambda *a, u=tip_url: _run_alembic(u, *a),
                        lambda u=tip_url: _current_set(u), lambda u=tip_url: _schema_fingerprint(u))
                    for pr in tip_problems:
                        fail(f"branch tip {tip['head']}: {pr}")
                    if not tip_problems:
                        print(f"ok: {tip['head']} -> {sorted(tip['expected'])} -> {tip['head']} -> {head}; "
                              f"schema identical after the round trip and equal to a straight upgrade")

        step("4. earlier revision -> head")
        target = chain[min(5, len(chain) - 1)]            # five migrations behind the head
        _run_alembic(older, "upgrade", target)
        if _current(older) != target:
            fail(f"could not build a database at {target}")
        _run_alembic(older, "upgrade", "head")
        if _current(older) != head:
            fail(f"upgrade from {target} ended at {_current(older)!r}, expected {head!r}")
        else:
            print(f"ok: {target} -> {head}")
        for d in check_structural_drift(older):
            fail(f"structural drift after the upgrade path: {d}")

        step("5. /health/ready on the app")
        if not fresh_at_head:
            print(f"SKIPPED: step 3 left the database away from {head} and it could not be restored, so a readiness "
                  "answer would say nothing about the app (this is not a pass: the run is already failed)")
        else:
            status, body = _readiness(fresh, port)
            print(f"database at head -> HTTP {status}")
            if status != 200 or '"ready"' not in body:
                fail(f"expected 200 ready at head, got {status}: {body[:200]}")
            behind = plan["parents"][0] if plan else chain[1]            # a revision the head descends from
            _admin_exec(fresh, "UPDATE alembic_version SET version_num = '%s'" % behind)
            status, body = _readiness(fresh, port)
            print(f"database one revision behind -> HTTP {status}")
            if status != 503 or "not_ready" not in body:
                fail(f"expected 503 not_ready when the schema is behind, got {status}: {body[:200]}")
    except Exception as exc:
        fail(f"error while checking: {exc}")
    finally:
        for n in names.values():
            try:
                _admin_exec(admin_url, f'DROP DATABASE IF EXISTS "{n}"')
            except Exception as exc:                       # never hide the real result behind a cleanup error
                print(f"warning: could not drop {n}: {exc}")

    print()
    if failures:
        print(f"MIGRATION CHECKS FAILED ({len(failures)}):")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("MIGRATION CHECKS PASSED")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("graph")
    g.add_argument("--script-location", default=str(DEFAULT_SCRIPT_LOCATION))
    d = sub.add_parser("drift")
    d.add_argument("--database-url", required=True)
    f = sub.add_parser("full")
    f.add_argument("--admin-url", required=True, help="postgresql://user:password@host:port/postgres (needs CREATE DATABASE)")
    f.add_argument("--port", type=int, default=8765)
    a = ap.parse_args(argv)

    if a.cmd == "graph":
        probs = check_graph(Path(a.script_location))
        if probs:
            print("MIGRATION GRAPH INVALID:")
            for p in probs:
                print(f"  - {p}")
            return 1
        print("migration graph ok")
        return 0
    if a.cmd == "drift":
        probs = check_structural_drift(a.database_url)
        if probs:
            print("STRUCTURAL DRIFT between models and database:")
            for p in probs:
                print(f"  - {p}")
            return 1
        print("no structural drift")
        return 0
    return run_full(a.admin_url, a.port)


if __name__ == "__main__":
    sys.exit(main())
