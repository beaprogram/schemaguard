from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from concurrent.futures import ThreadPoolExecutor
import json
import sqlite3
import subprocess
import sys

from schemaguard import apply, GateFailed, load_migration, review


class MigrationTests(TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.directory = Path(scratch.name)
        self.database = self.directory / "loans.db"
        self.plan = self.directory / "plan.json"
        with closing(sqlite3.connect(self.database)) as connection:
            connection.executescript(Path("examples/fixture.sql").read_text())
        self.migration = load_migration("examples/add-status.json")

    def columns(self):
        with closing(sqlite3.connect(self.database)) as connection:
            return [column[1] for column in connection.execute("PRAGMA table_info(loans)")]

    def prepare(self):
        result = review(self.database, self.migration)
        self.plan.write_text(json.dumps(result))
        return result

    def test_review_preserves_original_and_concurrent_apply_is_idempotent(self):
        decision = self.prepare()
        self.assertNotIn("status", self.columns())
        self.assertEqual(decision["rows_before"], decision["rows_after"])
        with ThreadPoolExecutor(max_workers=2) as executor:
            def worker(_):
                return apply(self.database, self.migration, self.plan)["status"]
            self.assertCountEqual(["applied", "already_applied"], list(executor.map(worker, (1, 2))))
        self.assertIn("status", self.columns())

    def test_plan_detects_changed_data(self):
        self.prepare()
        with sqlite3.connect(self.database) as connection:
            connection.execute("UPDATE loans SET user_code='modified' WHERE id=1")
        with self.assertRaisesRegex(GateFailed, "database changed"):
            apply(self.database, self.migration, self.plan)
        self.assertNotIn("status", self.columns())

    def test_failed_assertion_and_sql_transaction_escape_do_not_commit(self):
        name, sql, _, digest = self.migration
        with self.assertRaisesRegex(GateFailed, "Invariant failed"):
            review(self.database, (name, sql, [{"label": "false", "query": "SELECT 0"}], digest))
        with self.assertRaisesRegex(sqlite3.DatabaseError, "authorized"):
            review(self.database, (name, [*sql, "COMMIT;"], [], digest))
        self.assertNotIn("status", self.columns())

    def test_apply_rejects_a_different_result_without_committing(self):
        plan = self.prepare()
        plan["database_after_sha256"] = "0" * 64
        self.plan.write_text(json.dumps(plan))
        with self.assertRaisesRegex(GateFailed, "differs from the reviewed result"):
            apply(self.database, self.migration, self.plan)
        self.assertNotIn("status", self.columns())

    def test_process_exit_with_uncommitted_ddl_recovers_original(self):
        command = (
            "import os,sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute('BEGIN IMMEDIATE');"
            "c.execute('ALTER TABLE loans ADD COLUMN interrupted TEXT'); os._exit(97)"
        )
        completed = subprocess.run([sys.executable, "-c", command, self.database], check=False)
        self.assertEqual(97, completed.returncode)
        self.assertNotIn("interrupted", self.columns())
        self.prepare()
        self.assertEqual("applied", apply(self.database, self.migration, self.plan)["status"])
