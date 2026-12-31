"""Repeated independent live exchanges. Every tenth run drops the first decision."""
import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def trial(i):
    drop = i % 10 == 0
    env = dict(os.environ, NDN_LAB_DROP_FIRST_DECISION="1" if drop else "0")
    proc = subprocess.run([sys.executable, "live.py"], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=30)
    if proc.returncode or "Non-existent nexthop" in proc.stderr:
        raise RuntimeError(f"trial {i} failed\n{proc.stderr}")
    record = json.loads(proc.stdout)
    if record["python"]["verifiedReceipt"] != record["javascript"]["receipt"]:
        raise ValueError("missing signed receipt")
    if drop and record["python"]["decisionAttempts"] < 2:
        raise ValueError("retry not exercised")
    return int(drop)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=20)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("runs must be positive")
    with ThreadPoolExecutor(max_workers=3) as pool:
        retries = list(pool.map(trial, range(args.runs)))
    print(json.dumps({"passed": len(retries), "forcedRetries": sum(retries)}))
