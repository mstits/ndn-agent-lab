"""Verify that indexing, migration and deletion preserve signed records in both archives."""

import argparse
import json
import sqlite3
import subprocess
import tempfile
from pathlib import Path

from model_assets import MODEL

CLI = Path(__file__).resolve().parent.parent / "ndn-svs-rs/target/release/ndn-agent"


def exercise(home, previous):
    def call(op, *args, data=None, exe=CLI, succeeds=True):
        result = subprocess.run(
            [exe, op, home, *args], input=data, capture_output=True, text=True, timeout=90, check=False
        )
        if not succeeds:
            assert result.returncode != 0, op
            return
        if result.returncode:
            raise RuntimeError(op + ": " + result.stderr)
        return json.loads(result.stdout) if result.stdout.strip() else None

    call("init", "reader", "/lab", exe=previous)
    call("semantic", MODEL, exe=previous)
    call("init-index", exe=previous)
    docs = [
        {"topic": f"Dispatch {i}", "text": "The operator calibrated the station instruments."}
        for i in range(320)
    ]
    docs.append({"topic": "Repair", "text": "Indigoquartz gaskets fit the oldest engine."})
    raw = "".join(json.dumps(row) + "\n" for row in docs)
    for name, put, search, migrate, delete in [
        ("archive", "archive", "prepare", "index-terms", "forget"),
        ("contributions", "contribute", "contributions", "index-contribution-terms", "uncontribute"),
    ]:
        db = home / (name + ".sqlite3")
        assert call(put, data=raw, exe=previous)["added"] == len(docs)
        hit = call(search, "Repair")["evidence"][0]
        if previous != CLI:
            # A failed backfill must leave both the metadata and the old reader intact.
            with sqlite3.connect(db) as conn:
                slot, packet = conn.execute(
                    "SELECT slot,data FROM docs ORDER BY slot DESC LIMIT 1"
                ).fetchone()
                conn.execute("UPDATE docs SET data=zeroblob(length(data)) WHERE slot=?", (slot,))
            call(migrate, succeeds=False)
            with sqlite3.connect(db) as conn:
                assert not conn.execute("SELECT 1 FROM sqlite_schema WHERE name='terms'").fetchone()
                conn.execute("UPDATE docs SET data=? WHERE slot=?", (packet, slot))
            assert call(search, "Repair", exe=previous)["evidence"][0] == hit
        for _ in range(2):
            assert call(migrate)["records"] == len(docs)
        if previous != CLI:
            call(put, data=raw, exe=previous, succeeds=False)
        assert call(put, data=raw)["added"] == 0
        assert call(search, "indigoquartz gasket")["evidence"][0] == hit
        assert b"indigoquartz" not in db.read_bytes().lower()
        with sqlite3.connect(db) as conn:
            rows = conn.execute("SELECT tag,block,data FROM terms").fetchall()
            assert rows and all(len(tag) == 48 for tag, _, _ in rows)
            conn.execute("UPDATE terms SET data=zeroblob(length(data))")
        call(search, "indigoquartz gasket", succeeds=False)
        with sqlite3.connect(db) as conn:
            conn.executemany(
                "UPDATE terms SET data=? WHERE tag=? AND block=?", [(v, t, b) for t, b, v in rows]
            )
        call(delete, hit["id"])
        assert hit["id"] not in {v["id"] for v in call(search, "indigoquartz gasket")["evidence"]}
        assert call(put, data=raw)["added"] == 1
        assert call(search, "indigoquartz gasket")["evidence"][0] == hit
        print(f"{name} passed with {len(docs)} records")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--previous", type=Path, default=CLI, help="Optional previous vector-only ndn-agent binary"
    )
    with tempfile.TemporaryDirectory() as tmp:
        exercise(Path(tmp) / "profile", parser.parse_args().previous)
