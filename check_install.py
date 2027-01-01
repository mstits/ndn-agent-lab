"""Verify a first install and a repeat install in an isolated profile."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile
import time


def check_install(hardware):
    with tempfile.TemporaryDirectory() as directory:
        home = Path(directory) / "consumer"

        def launch(*cmd, body=None):
            raw = subprocess.check_output([*cmd, "--profile", home], input=body, text=True,
                                          cwd=Path(__file__).resolve().parent)
            return json.loads(raw)

        cmd = ["./install"] + (["--device"] if hardware else [])
        status = launch(*cmd)
        assert status["deviceEnrolled"] == hardware and status["encrypted"]
        assert status["index"]["records"] == 0
        pin = launch("./agent", "device-pin")
        row = {"topic": "Vehicle service", "text": "Replace worn automobile tyres at the garage."}
        assert launch("./agent", "archive", body=json.dumps(row))["added"] == 1
        task = "Where can I get new car tires?"
        record, = launch("./agent", "prepare", task)["evidence"]
        assert launch(*cmd)["index"]["records"] == 1
        assert launch("./agent", "device-pin") == pin
        assert launch("./agent", "prepare", task)["evidence"] == [record]
        # Drop a streaming writer without EOF after one durable batch and a partial batch.
        rows = "".join(json.dumps({"topic": f"Batch {i}", "text": "Test station log"}) + "\n"
                       for i in range(8300))
        root = Path(__file__).resolve().parent
        with subprocess.Popen(["./agent", "archive", "--profile", home], cwd=root, text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as writer:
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
        print("Interrupted 8,300-row import recovered the missing 108 rows without duplicates")
        print("Install, repeat install, identity preservation and cross-process lookup passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hardware", action="store_true")
    check_install(parser.parse_args().hardware)
