#!/bin/sh
set -eu
cd "$(dirname "$0")"
(
  cd ../ndn-svs-rs
  cargo fmt --all --check
  cargo test --locked --workspace --all-features
  cargo clippy --locked --workspace --all-targets --all-features -- -D warnings
)
(
  cd ../ndn-repo-rs
  cargo fmt --all --check
  cargo test --locked
  cargo clippy --locked --all-targets -- -D warnings
)
(
  cd ../ndn-mcp-rs
  cargo fmt --all --check
  cargo test --locked
  cargo clippy --locked --all-targets -- -D warnings
)
.venv/bin/python -m unittest -v
node --test test_register.mjs
node test_binding.mjs
.venv/bin/python live.py
.venv/bin/python stress.py --runs 1
.venv/bin/python live.py --restore evidence/two-machines-snapshot
