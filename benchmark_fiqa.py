"""Reproduce the BEIR FiQA test split against a disposable encrypted archive and SQLite FTS5."""

import argparse
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile
from collections import defaultdict
from math import log2
from pathlib import Path
from statistics import median

import ndn_core

from model_assets import MODEL

ROOT = Path(__file__).resolve().parent
CLI = ROOT.parent / "ndn-svs-rs/target/release/ndn-agent"
URL = "https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/fiqa.zip"
SHA256 = "32c7df99ed21252fdfb2cf3f5673502a8d245ee0c44c4a133570d92ce2b3ad02"


def data(download):
    dest = ROOT / ".build/eval/fiqa.zip"
    if not dest.exists() and download:
        dest.parent.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            archive = Path(tmp) / "download.zip"
            subprocess.run(
                [
                    "curl",
                    "-fsSL",
                    "--proto",
                    "=https",
                    "--proto-redir",
                    "=https",
                    "--max-filesize",
                    "50000000",
                    "--max-time",
                    "120",
                    "-o",
                    archive,
                    URL,
                ],
                check=True,
            )
            if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
                raise ValueError("unexpected BEIR archive")
            archive.rename(dest)
    if not dest.exists():
        raise FileNotFoundError("Supply .build/eval/fiqa.zip or pass --download")
    if hashlib.sha256(dest.read_bytes()).hexdigest() != SHA256:
        raise ValueError("unexpected BEIR archive")
    return zipfile.ZipFile(dest)


def score(runs):
    hits1 = hits3 = empty = 0
    reciprocal = ndcg = recall = 0
    times = []
    for relevant, found, ms in runs:
        times.append(ms)
        empty += not found
        hits1 += bool(found and found[0] in relevant)
        ranks = [i for i, item in enumerate(found, 1) if item in relevant]
        hits3 += bool(ranks)
        reciprocal += 1 / ranks[0] if ranks else 0
        recall += len(ranks) / len(relevant)
        ndcg += sum(1 / log2(r + 1) for r in ranks) / sum(
            1 / log2(i + 2) for i in range(min(len(relevant), 3))
        )
    n = len(runs)
    return {
        "queries": n,
        "hit1": hits1,
        "hit3": hits3,
        "noEvidence": empty,
        "mrr3": round(reciprocal / n, 5),
        "ndcg3": round(ndcg / n, 5),
        "recall3": round(recall / n, 5),
        "medianMs": round(median(times), 2),
        "p95Ms": round(sorted(times)[(n * 95 + 99) // 100 - 1], 2),
    }


def benchmark(archive, profile, split):
    for op, args in [("init", ["reader", "/bench/fiqa"]), ("semantic", [MODEL]), ("init-index", [])]:
        subprocess.run([CLI, op, profile, *args], check=True, stdout=subprocess.DEVNULL)
    agent = ndn_core.Agent(profile)
    ids = defaultdict(set)
    with archive.open("fiqa/qrels/" + split + ".tsv") as qrels:
        next(qrels)
        for line in qrels:
            q, doc, grade = line.decode().split()
            if int(grade) > 0:
                ids[q].add(doc)
    fts = sqlite3.connect(":memory:")
    fts.execute("PRAGMA temp_store=MEMORY")
    fts.execute("CREATE VIRTUAL TABLE reference USING fts5(body, id UNINDEXED)")
    batch = []
    short = skipped = total = loaded = 0
    with archive.open("fiqa/corpus.jsonl") as corpus:
        for line in corpus:
            item = json.loads(line)
            total += 1
            body = " ".join(item["text"].split())
            if not body:
                skipped += 1
                continue
            if len(body.encode()) > 3000:
                short += 1
                body = body.encode()[:3000].decode(errors="ignore")
            doc = str(item["_id"])
            batch.append({"topic": "FiQA " + doc, "text": body})
            fts.execute("INSERT INTO reference VALUES (?,?)", (body, doc))
            if len(batch) == 4096:
                loaded += agent.archive(batch)
                batch = []
        if batch:
            loaded += agent.archive(batch)
    assert loaded == total - skipped == agent.index_stats()["records"]
    print("Indexed", loaded, "nonempty documents", file=sys.stderr, flush=True)
    rust = []
    bm25 = []
    with archive.open("fiqa/queries.jsonl") as queries:
        for line in queries:
            row = json.loads(line)
            q = str(row["_id"])
            if q not in ids:
                continue
            task = row["text"]
            start = time.perf_counter()
            result = agent.prepare(task)
            found = [h["topic"].split()[1] for h in result["evidence"]]
            rust.append((ids[q], found, (time.perf_counter() - start) * 1000))
            start = time.perf_counter()
            tokens = dict.fromkeys(re.findall(r"\w+", task.lower()))
            expression = " OR ".join('"' + word + '"' for word in tokens)
            matches = fts.execute(
                "SELECT id FROM reference WHERE reference MATCH ? ORDER BY rank LIMIT 3", (expression,)
            )
            bm25.append((ids[q], [r[0] for r in matches], (time.perf_counter() - start) * 1000))
            if len(rust) % 100 == 0:
                print("Scored", len(rust), file=sys.stderr, flush=True)
    fts.close()
    assert len(rust) == len(ids)
    return {
        "dataset": "BEIR FiQA",
        "source": URL,
        "sha256": SHA256,
        "split": split,
        "sourceRows": total,
        "nonemptyIndexed": loaded,
        "emptySkipped": skipped,
        "truncatedTo3000Bytes": short,
        "titles": "Synthetic FiQA and document ID. Whitespace normalized for both systems.",
        "rust": "Encrypted SQLite, pinned potion-base-8M, verified signed packets, prepare limits of 3 notes and 4096 text bytes",
        "reference": "In-memory SQLite FTS5 BM25 OR over distinct query terms. Top 3 without a byte budget or verification.",
        "signedArchive": score(rust),
        "bm25": score(bm25),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--split", choices=["dev", "test"], default="test")
    args = parser.parse_args()
    with data(args.download) as archive, tempfile.TemporaryDirectory() as t:
        print(json.dumps(benchmark(archive, Path(t) / "reader", args.split), indent=2))
