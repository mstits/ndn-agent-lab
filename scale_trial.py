"""Persistent signed memory test. Writes only to an isolated temporary profile."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from semantic_trial import CASES, UNRELATED, MODEL

BINARY = Path(__file__).resolve().parent.parent / "ndn-svs-rs/target/release/ndn-agent"
ZONES = "northern eastern western southern upper lower central coastal rural warehouse hill valley port platform school fleet".split()
PARTS = ("compressor cable antenna pump meter circuit antenna conveyor junction sensor valve turbine panel radiator "
         "tunnel library gallery rail bridge tunnel stack tower frame clinic campus workshop kettle station").split()
ACTIONS = ("reviewed repaired inspected tested replaced recorded moved adjusted installed secured cleaned aligned "
           "checked calibrated opened closed routed examined scheduled logged").split()


def fixture(i):
    area = ZONES[(i * 47 + i // 439) % len(ZONES)]
    item = PARTS[(i * 23 + i // 65) % len(PARTS)]
    action = ACTIONS[(i * 7 + i // 37) % len(ACTIONS)]
    return f"{area} {item} log {i}", f"Team {i % 311} {action} the {item} at station {(i*37)%1777}."


def run(home, count):
    def invoke(op, *args, data=None):
        raw = subprocess.check_output([BINARY, op, home, *args], input=data, text=True)
        return json.loads(raw) if raw else None
    invoke("init", "archivist", "/lab/scale")
    invoke("semantic", MODEL)
    invoke("init-index")
    targets = {i * (count - 1) // (len(CASES) - 1): row[:2] for i, row in enumerate(CASES)}
    start = time.monotonic()
    with subprocess.Popen([BINARY, "archive", home], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        for i in range(count):
            title, body = targets[i] if i in targets else fixture(i)
            proc.stdin.write(json.dumps({"topic": title, "text": body}) + "\n")
            if (i + 1) % 100000 == 0:
                print(f"{i+1:,} streamed in {time.monotonic()-start:.1f}s", file=sys.stderr, flush=True)
        proc.stdin.close()
        response = proc.stdout.read()
        assert proc.wait() == 0
    seconds = time.monotonic() - start
    inserted = json.loads(response)
    stats = invoke("index")
    assert stats["records"] == inserted["added"] == count
    assert invoke("archive", data=json.dumps(dict(zip(("topic","text"), targets[0])))+"\n")["added"] == 0
    report = {"fixture": "synthetic maintenance logs plus eight hand-written notes",
              "index": stats, "buildSecondsIncludingInput": round(seconds, 2),
              "recordsPerSecond": round(count/seconds), "idempotentRetry": True, "queries": []}
    for title, _, query in CASES + [(None,None,q) for q in UNRELATED]:
        start = time.monotonic()
        hits = invoke("prepare", query)["evidence"]
        elapsed = round((time.monotonic()-start)*1000,2)
        report["queries"].append({"query":query, "expected":title, "first":hits[0]["topic"] if hits else None,
                                  "coldProcessMs":elapsed})
    report["topMatches"] = sum(row["first"] == row["expected"] for row in report["queries"][:len(CASES)])
    report["unrelatedAbstentions"] = sum(row["first"] is None for row in report["queries"][len(CASES):])
    for i in (0, count//2, count-1):
        title = targets[i][0] if i in targets else fixture(i)[0]
        hit = invoke("prepare", title)["evidence"][0]
        assert hit["topic"] == title and invoke("read", hit["id"]) == hit
    report["exactTitleAndReadChecks"] = 3
    invoke("forget",hit["id"])
    assert invoke("index")["records"] == count-1
    assert hit["id"] not in [h["id"] for h in invoke("prepare", title)["evidence"]]
    report["deletionVerified"] = True
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--records", type=int, default=10000)
    args = parser.parse_args()
    if args.records < 100: parser.error("use at least 100 records")
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(run(Path(tmp) / "scale",args.records),indent=2))
