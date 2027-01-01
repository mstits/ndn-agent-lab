#!/bin/sh
set -eu
cd "$(dirname "$0")"
stage="$(mktemp -d .build/trial.XXXXXXXX)"
trap 'rm -rf "$stage"' EXIT
.venv/bin/python agent_trial.py > "$stage/agent.json"
.venv/bin/python federated_trial.py > "$stage/federated.json"
.venv/bin/python lifecycle.py > "$stage/lifecycle.json"
.venv/bin/python mesh.py --cycles 3 --loss --save "$stage/archive.ndn" > "$stage/report.json"
.venv/bin/python verify_mesh.py "$stage/report.json" "$stage/archive.ndn"
.venv/bin/python stress.py --container --runs 2
