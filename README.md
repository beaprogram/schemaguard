# SchemaGuard

A review gate for SQLite migrations. SchemaGuard rehearses a change on a consistent database backup, evaluates explicit data invariants, and writes a review plan with before-and-after row counts and fingerprints. Applying the reviewed change holds SQLite's write lock while checking the fingerprints and committing both the change and its ledger entry.

## Demo

```sh
python3 -m unittest -v
python3 demo.py
```

The demo backfills normalized lending status in a disposable database. It prints the review, applies it once, and shows an idempotent second invocation.

## Apply your own reviewed change

```sh
python3 schemaguard.py review example.db examples/add-status.json plan.json
python3 schemaguard.py apply example.db examples/add-status.json plan.json
```

A migration definition contains a stable ID, SQL in the manifest directory, and Boolean SQL assertions. Review uses SQLite's backup operation. Assertions execute through a read-only authorizer. Apply rejects a changed migration, changed starting database, or a result that differs from the rehearsal. A failure rolls back schema and data together. A successfully applied ID is replay-safe for identical content.

Verification covers a process exiting with uncommitted DDL, concurrent applies, stale reviews and failed invariants. Full-database fingerprints intentionally trade review time and memory for a simple consistency guarantee on small SQLite databases.

## Installable release

Download the [latest SchemaGuard archive](https://github.com/beaprogram/schemaguard/releases/latest) and its checksum. Run it with Python 3.11 or later. The same archive accepts your SQLite database and migration manifest.

```sh
shasum -a 256 -c SHA256SUMS
python3 schemaguard.pyz --help
```

Run `python3 build_release.py` to reproduce the package from source.
