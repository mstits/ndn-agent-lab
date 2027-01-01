"""Check v1 to v2 migration using an operator-supplied previous release CLI."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from model_assets import MODEL


def check(previous):
    binary = Path(__file__).resolve().parents[1] / "ndn-svs-rs/target/release/ndn-agent"

    def call(cli, op, home, *args, data=None):
        return json.loads(subprocess.check_output([cli, op, home, *args], text=True, input=data))

    with tempfile.TemporaryDirectory() as tmp:
        old, new = Path(tmp) / "old", Path(tmp) / "new"
        call(previous, "init", old, "test", "/test/upgrade")
        call(previous, "semantic", old, MODEL)
        call(previous, "init-index", old)
        active = call(previous, "remember", old, "Shift", data="Inspect the beacon")
        call(previous, "archive", old, data=json.dumps({"topic": "Vehicle service", "text": "Check tyres"}))
        archived = call(previous, "prepare", old, "Vehicle service")["evidence"][0]
        originals = {p.name: p.read_bytes() for p in old.iterdir()}
        assert call(binary, "upgrade", old, new) == 1
        assert call(binary, "read", new, active["id"]) == active
        assert call(binary, "read", new, archived["id"]) == archived
        assert call(binary, "recipient", new).startswith("mlkem1024:")
        assert originals == {p.name: p.read_bytes() for p in old.iterdir()}
        assert not (new / "vault.agekey").exists()
        print("Legacy migration preserved both signed citations and every source file")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("previous", type=Path)
    check(p.parse_args().previous)
