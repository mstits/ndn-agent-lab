"""Evaluate a pinned embedding model against the same profile in keyword mode."""
import json
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
CLI = ROOT.parent / "ndn-svs-rs/target/debug/ndn-agent"
MODEL = ROOT / ".build/potion"
CASES = [
    ("Battery maintenance", "Recharge depleted cells using the dock charger.", "Restore power to a drained accumulator"),
    ("Vehicle service", "Replace worn automobile tyres at the garage.", "Where can I get new car tires?"),
    ("Flight arrangements", "Reserve airline tickets before departure.", "Book a plane journey"),
    ("Access recovery", "Reset forgotten passwords using the account portal.", "I lost my login credentials"),
    ("Food storage", "Keep fresh vegetables chilled inside the refrigerator.", "How should I cool produce?"),
    ("Weather warning", "Thunderstorms and heavy rainfall are expected tonight.", "Will it be wet and stormy this evening?"),
    ("Document archive", "Preserve copies of files on a separate backup drive.", "How can we prevent data loss?"),
    ("Harbor operations", "Inspect mooring lines and anchor chains before sailing.", "Check the boat ropes"),
]
UNRELATED = ["Who composed the opera Carmen?", "How many moons orbit Jupiter?", "Explain the rules of chess"]


def command(home, op, *args, body=None):
    out = subprocess.check_output([CLI, op, home, *args], text=True, input=body, timeout=30)
    return json.loads(out)


def benchmark():
    import ndn_core
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "pilot"
        command(home, "init", "reader", "/lab/eval")
        for title, text, _ in CASES:
            command(home, "remember", title, body=text)
        agent = ndn_core.Agent(home)
        report = {"documents": len(CASES), "negativeQueries": UNRELATED}
        for method in ("lexical", "hybrid"):
            if method == "hybrid":
                report["model"] = command(home, "semantic", MODEL)
            rows = []
            for title, _, task in CASES:
                answer = agent.prepare(task)
                hits = [item["topic"] for item in answer["evidence"]]
                rows.append({"task": task, "expected": title, "topics": hits,
                             "topMatch": bool(hits and hits[0] == title)})
            misses = [[h["topic"] for h in agent.prepare(q)["evidence"]] for q in UNRELATED]
            report[method] = {"topMatches": sum(row["topMatch"] for row in rows),
                              "rows": rows, "unrelatedHits": misses}
    return report


if __name__ == "__main__":
    print(json.dumps(benchmark(), indent=2))
