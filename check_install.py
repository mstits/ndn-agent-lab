"""Verify a first install and a repeat install in an isolated profile."""

import argparse
import json
import subprocess
import tempfile
import time
from pathlib import Path


def check_install(hardware):
    with tempfile.TemporaryDirectory() as directory:
        home = Path(directory) / "consumer"

        def launch(*cmd, body=None):
            raw = subprocess.check_output(
                [*cmd, "--profile", home], input=body, text=True, cwd=Path(__file__).resolve().parent
            )
            return json.loads(raw)

        cmd = ["./install"] + (["--device"] if hardware else [])
        status = launch(*cmd)
        assert status["deviceEnrolled"] == hardware and status["encrypted"]
        assert status["index"]["records"] == 0
        pin = launch("./agent", "device-pin")
        row = {"topic": "Vehicle service", "text": "Replace worn automobile tyres at the garage."}
        assert launch("./agent", "archive", body=json.dumps(row))["added"] == 1
        task = "Where can I get new car tires?"
        (record,) = launch("./agent", "prepare", task)["evidence"]
        if hardware:
            assert status["vaultProtection"] == "software"
            public = launch("./agent", "recipient")
            active = launch("./agent", "remember", "Station code", body="Desk 125")
            shared = {"topic": "Approved bulletin", "text": "Gate B closes at noon."}
            assert launch("./agent", "contribute", body=json.dumps(shared))["added"] == 1
            approved = launch("./agent", "contributions", shared["topic"])["evidence"]
            assert len(approved) == 1 and approved[0]["topic"] == shared["topic"]
            cmd.append("--hardware-vault")
            assert launch(*cmd)["vaultProtection"] == "SecureEnclave.MLKEM1024"
            assert launch("./agent", "contributions", shared["topic"])["evidence"] == approved
            assert launch("./agent", "recipient") == public
            assert launch("./agent", "prepare", "Station code")["evidence"][0] == active
            assert launch("./agent", "vault-lock") == "SecureEnclave.MLKEM1024"
        assert launch(*cmd)["index"]["records"] == 1
        assert launch("./agent", "device-pin") == pin
        assert launch("./agent", "prepare", task)["evidence"] == [record]
        # Drop a streaming writer without EOF after one durable batch and a partial batch.
        rows = "".join(
            json.dumps({"topic": f"Batch {i}", "text": "Test station log"}) + "\n" for i in range(8300)
        )
        root = Path(__file__).resolve().parent
        with subprocess.Popen(
            ["./agent", "archive", "--profile", home],
            cwd=root,
            text=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as writer:
            try:
                writer.stdin.write(rows)
                writer.stdin.flush()
                deadline = time.monotonic() + 45
                while launch("./agent", "index")["records"] == 1:
                    if time.monotonic() > deadline:
                        raise TimeoutError("No batch committed")
                    time.sleep(0.15)
            finally:
                writer.kill()
                writer.wait()
        assert launch("./agent", "index")["records"] == 8193
        replay = launch("./agent", "archive", body=rows)
        assert replay["added"] == 108 and replay["index"]["records"] == 8301
        assert launch("./agent", "prepare", task)["evidence"][0] == record
        if hardware:
            key = home / "vault.key"
            sealed = key.read_bytes()
            assert sealed.startswith(b"NDN-V2-ENCLAVE") and b"NDN-V2-SOFTWARE" not in sealed
            key.write_bytes(sealed[:-10])
            failed = subprocess.run(
                ["./agent", "vault-lock", "--profile", home], cwd=root, capture_output=True, check=False
            )
            assert failed.returncode and key.read_bytes() == sealed[:-10]
            key.write_bytes(sealed)
            assert launch("./agent", "recipient") == public
            print("Hardware rewrap preserved identities and rejected a damaged envelope")
        print("Interrupted 8,300-row import recovered the missing 108 rows without duplicates")
        print("Install, repeat install, identity preservation and cross-process lookup passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hardware", action="store_true")
    check_install(parser.parse_args().hardware)
