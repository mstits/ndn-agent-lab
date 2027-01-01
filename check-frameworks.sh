#!/bin/sh
set -eu
cd "$(dirname "$0")"
export LANGCHAIN_TRACING=false LANGCHAIN_TRACING_V2=false LANGSMITH_TRACING=false
.venv/bin/python framework_trial.py
.venv/bin/python semantic_trial.py > .build/semantic.json
.venv/bin/python - <<'PY'
import json
from pathlib import Path
report = json.loads(Path(".build/semantic.json").read_text())
lexical, hybrid = report["lexical"]["topMatches"], report["hybrid"]["topMatches"]
assert hybrid >= 6 and hybrid > lexical and not any(report["hybrid"]["unrelatedHits"])
print(f"Top hits across {report['documents']} paraphrases, lexical {lexical}, hybrid {hybrid}")
PY
