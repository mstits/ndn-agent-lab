"""Repeated independent live exchanges. Every tenth run drops a Sync announcement, a segment and a decision."""
import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def trial(i, *, machines, container):
    drop = i % 10 == 0
    env = os.environ.copy()
    env["NDN_LAB_SLOW_REVIEW"] = "1" if drop else "0"
    for kind in ("DECISION", "SEGMENT", "SYNC"):
        env["NDN_LAB_DROP_FIRST_" + kind] = "1" if drop else "0"
    command = [sys.executable, "machines.py" if machines else "live.py"]
    if container:
        command.append("--container")
    proc = subprocess.run(command, cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=30)
    if proc.returncode or "Non-existent nexthop" in proc.stderr:
        raise RuntimeError(f"trial {i} failed\n{proc.stderr}")
    record = json.loads(proc.stdout)
    review = record["reviewer" if machines else "python"]
    analysis = record["analyst" if machines else "javascript"]
    if review["verifiedReceipt"] != analysis["receipt"]:
        raise ValueError("missing signed receipt")
    if analysis["segments"] != 3 or analysis["bytes"] != 12288:
        raise ValueError("incomplete object")
    if drop and any(review[key] < 2 for key in
                    ("decisionAttempts", "middleSegmentRequests", "syncAttempts")):
        raise ValueError("retry not exercised")
    if drop and review["decisionRequests"] < 3:
        raise ValueError("delayed review not exercised")
    return int(drop)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=20)
    hosts = parser.add_mutually_exclusive_group()
    hosts.add_argument("--container", action="store_true", help="Exercise macOS and the Docker image")
    hosts.add_argument("--machines", action="store_true", help="Exercise macOS and the prepared Linux VM")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("runs must be positive")
    machines = args.machines or args.container
    with ThreadPoolExecutor(max_workers=1 if machines else 3) as pool:
        run = partial(trial, machines=machines, container=args.container)
        retries = list(pool.map(run, range(args.runs)))
    print(json.dumps({"passed": len(retries), "forcedRetries": sum(retries)}))
