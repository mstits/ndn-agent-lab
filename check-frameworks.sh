#!/bin/sh
set -eu
cd "$(dirname "$0")"
export LANGCHAIN_TRACING=false LANGCHAIN_TRACING_V2=false LANGSMITH_TRACING=false
export PYDANTIC_AI_NO_BANNER=1 PYDANTIC_AI_NO_VERSION_CHECK=1
.venv/bin/python framework_trial.py
.venv/bin/python runtime_trial.py
.venv/bin/python semantic_trial.py > .build/semantic.json
.venv/bin/python retrieval_trial.py --binary .build/bin/ndn-agent --archive --sdk > .build/retrieval-check.json
.venv/bin/python - <<'PY'
import json
from pathlib import Path
r = json.loads(Path(".build/retrieval-check.json").read_text())
assert r["top1"] >= 29 and r["top3"] >= 30 and r["abstentions"] == r["negatives"]
report = json.loads(Path(".build/semantic.json").read_text())
lexical, hybrid = report["lexical"]["topMatches"], report["hybrid"]["topMatches"]
assert hybrid == 8 and hybrid > lexical and not any(report["hybrid"]["unrelatedHits"])
print(f"Top hits across {report['documents']} paraphrases, lexical {lexical}, hybrid {hybrid}")
PY
