"""Check on-use rotation across independent processes in a disposable offline profile."""

import argparse
import json
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CLI = Path(__file__).resolve().parent.parent / "ndn-svs-rs/target/release/ndn-agent"


def run(hardware):
    with tempfile.TemporaryDirectory() as tmp:
        profile = Path(tmp) / "rotation"

        def cli(op, *args, body=None):
            return json.loads(
                subprocess.check_output([CLI, op, profile, *args], input=body, text=True, timeout=45)
            )

        cli("init-hardware" if hardware else "init", "publisher", "/rotation")
        cli("remember", "Ferry", body="board at Pier Twelve")
        initial = cli("auth-init", "10")
        assert initial["generation"] == 1 and cli("auth-status") == initial
        assert initial["root_protection"] == ("SecureEnclave.MLDSA87" if hardware else "vault")
        time.sleep(max(0, initial["expires"] - time.time() + 0.1))
        with ThreadPoolExecutor(max_workers=3) as threads:
            results = list(threads.map(cli, ["auth-status"] * 3))
        renewed = results[0]
        assert all(reply == renewed for reply in results)
        assert renewed["issued"] >= initial["expires"] and renewed["generation"] == 2
        current = cli("auth-rotate")
        assert current["generation"] == 3 and cli("auth-status") == current
        assert len({v["key_id"] for v in (initial, renewed, current)}) == 3
        assert initial["root_pin"] == renewed["root_pin"] == current["root_pin"]
        assert "board at Pier Twelve" in json.dumps(cli("recall", "Pier"))
        return {
            "root": initial["root_protection"],
            "leaseSeconds": initial["interval_seconds"],
            "concurrentProcesses": len(results),
            "generations": [initial["generation"], renewed["generation"], current["generation"]],
            "memoryRetained": True,
            "sameRoot": True,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hardware", action="store_true")
    print(json.dumps(run(parser.parse_args().hardware), indent=2))
