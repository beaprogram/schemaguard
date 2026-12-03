from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
import sqlite3
import sys

ROOT = Path(__file__).parent

with TemporaryDirectory(prefix="schemaguard-") as scratch:
    database = Path(scratch) / "loans.db"
    plan = Path(scratch) / "approved.json"
    definition = ROOT / "examples" / "add-status.json"
    with sqlite3.connect(database) as connection:
        connection.executescript((ROOT / "examples" / "fixture.sql").read_text())
    for command in ("review", "apply", "apply"):
        run([sys.executable, str(ROOT / "schemaguard.py"), command, str(database), str(definition), str(plan)], check=True)
    with sqlite3.connect(database) as connection:
        print(connection.execute("SELECT id,status FROM loans ORDER BY id").fetchall())
