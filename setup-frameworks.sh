#!/bin/sh
set -eu
cd "$(dirname "$0")"
uv pip install --python .venv/bin/python -r frameworks/requirements.txt
npm ci --prefix frameworks --ignore-scripts --no-audit --no-fund
.venv/bin/python model_assets.py
