"""Review and apply deterministic SQLite schema changes under explicit invariants."""
from argparse import ArgumentParser
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import sys

LEDGER = "_schemaguard_runs"
ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
FORBIDDEN = {sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH, sqlite3.SQLITE_TRANSACTION,
             sqlite3.SQLITE_SAVEPOINT, sqlite3.SQLITE_PRAGMA}


class GateFailed(ValueError):
    pass


def load_migration(path):
    path = Path(path)
    manifest = json.loads(path.read_text())
    if set(manifest) != {"id", "sql", "assertions"} or not ID.fullmatch(manifest["id"]):
        raise GateFailed("Provide an ID, SQL filename and assertions")
    sql_path = (path.parent / manifest["sql"]).resolve()
    if not sql_path.is_relative_to(path.parent.resolve()):
        raise GateFailed("The SQL file must be inside the manifest directory")
    sql = sql_path.read_text()
    checks = manifest["assertions"]
    if not isinstance(checks, list) or not checks or any(
        not isinstance(check, dict) or set(check) != {"label", "query"}
        or not isinstance(check["label"], str) or not isinstance(check["query"], str)
        for check in checks
    ):
        raise GateFailed("At least one assertion with a label and SQL query is required")
    digest = sha256(json.dumps([manifest, sql], sort_keys=True).encode()).hexdigest()
    return manifest["id"], statements(sql), checks, digest


def statements(sql):
    offset = 0
    result = []
    for end, character in enumerate(sql, 1):
        if character == ";" and sqlite3.complete_statement(sql[offset:end]):
            result.append(sql[offset:end])
            offset = end
    if sql[offset:].strip() or not result:
        raise GateFailed("Terminate each SQL statement with a semicolon")
    return result


def fingerprint(connection):
    digest = sha256()
    for line in connection.iterdump():
        digest.update(line.encode() + b"\n")
    return digest.hexdigest()


def summary(connection):
    tables = connection.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
    counts = {}
    for (table,) in tables:
        if table != LEDGER:
            quoted = '"' + table.replace('"', '""') + '"'
            counts[table] = connection.execute(f"SELECT count(*) FROM {quoted}").fetchone()[0]
    return counts


def sqlite_authorizer(action, first, second, *_):
    writes = {sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE,
              sqlite3.SQLITE_DROP_TABLE, sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_ALTER_TABLE}
    if action == sqlite3.SQLITE_PRAGMA and first == "quick_check":
        return sqlite3.SQLITE_OK
    if action in FORBIDDEN or action in writes and LEDGER in (first, second):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def read_authorizer(action, *_):
    allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}
    return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY


def run(connection, migration, reviewed=None):
    name, sql, checks, digest = migration
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("BEGIN IMMEDIATE")
    try:
        before = fingerprint(connection)
        if reviewed and (reviewed["migration_sha256"] != digest or reviewed["migration"] != name):
            raise GateFailed("The migration changed since review")
        connection.execute(f"CREATE TABLE IF NOT EXISTS {LEDGER}(id TEXT PRIMARY KEY, digest TEXT NOT NULL)")
        previous = connection.execute(f"SELECT digest FROM {LEDGER} WHERE id=?", (name,)).fetchone()
        if previous:
            if previous[0] != digest:
                raise GateFailed("The migration ID was already used for different content")
            connection.rollback()
            return {"status": "already_applied", "migration": name}
        if reviewed and reviewed["database_sha256"] != before:
            raise GateFailed("The database changed since review; prepare a new plan")
        old_counts = summary(connection)
        try:
            connection.set_authorizer(sqlite_authorizer)
            for statement in sql:
                connection.execute(statement)
            connection.set_authorizer(read_authorizer)
            outcomes = []
            for check in checks:
                rows = connection.execute(check["query"]).fetchmany(2)
                if rows != [(1,)]:
                    raise GateFailed(f"Invariant failed: {check['label']}")
                outcomes.append(check["label"])
        finally:
            connection.set_authorizer(None)
        if connection.execute("PRAGMA foreign_key_check").fetchone():
            raise GateFailed("A foreign-key invariant failed")
        new_counts = summary(connection)
        after = fingerprint(connection)
        if reviewed and reviewed["database_after_sha256"] != after:
            raise GateFailed("The migrated data differs from the reviewed result")
        connection.execute(f"INSERT INTO {LEDGER} VALUES (?,?)", (name, digest))
        connection.commit()
        return {"status": "applied", "migration": name, "migration_sha256": digest, "database_sha256": before,
                "database_after_sha256": after, "rows_before": old_counts, "rows_after": new_counts, "assertions": outcomes}
    except BaseException:
        connection.rollback()
        raise


def open_existing(path, mode):
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=" + mode, uri=True, timeout=5)


def review(path, migration):
    with closing(open_existing(path, "ro")) as source, closing(sqlite3.connect(":memory:")) as snapshot:
        source.backup(snapshot)
        result = run(snapshot, migration)
        if result["status"] == "applied":
            result["status"] = "reviewed"
        return result


def apply(path, migration, plan_path):
    plan = json.loads(Path(plan_path).read_text())
    if plan.get("status") != "reviewed" or not {"migration", "migration_sha256", "database_sha256", "database_after_sha256"} <= plan.keys():
        raise GateFailed("A successful review plan is required")
    with closing(open_existing(path, "rw")) as connection:
        return run(connection, migration, plan)


def main():
    parser = ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("review", "apply"):
        arguments = commands.add_parser(command)
        arguments.add_argument("database")
        arguments.add_argument("migration")
        arguments.add_argument("plan", type=Path)
    args = parser.parse_args()
    try:
        migration = load_migration(args.migration)
        if args.command == "review":
            result = review(args.database, migration)
            with args.plan.open("x", encoding="utf-8") as out:
                json.dump(result, out, indent=2)
                out.write("\n")
        else:
            result = apply(args.database, migration, args.plan)
        print(json.dumps(result, indent=2))
    except (GateFailed, sqlite3.Error, OSError, AttributeError, TypeError, json.JSONDecodeError) as error:
        print(f"SchemaGuard: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
