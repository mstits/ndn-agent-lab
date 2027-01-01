#!/bin/bash
# Reuse the same pinned runtime artifacts as the optional OrbStack VM.
set -euo pipefail
cd "$(dirname "$0")"
case "${1:-}" in
  ""|--on-device) ;;
  *) echo "usage: $0 [--on-device]" >&2; exit 2 ;;
esac
./build-linux.sh
stage=$(mktemp -d .build/image.XXXXXXXX)
trap 'rm -rf "$stage"' EXIT
mkdir -p "$stage/bin" "$stage/bindings"
.venv/bin/python model_assets.py
mkdir -p "$stage/potion"
cp .build/potion/{config.json,model.safetensors,tokenizer.json} "$stage/potion/"
cp .build/vm-bin/{node,ndnd,ndn-peer,ndn-agent} "$stage/bin"
cp .build/vm-bin/ndn.node ../ndn-svs-rs/bindings/node/package.json "$stage/bindings"
cp -R node_modules "$stage/"
cp analyst.mjs register.mjs sync-peer.mjs "$stage/"
cp machines.py container_lab.py forwarder.py mesh_site.py package.json "$stage/"
cp linux-choice install-model.sh "$stage/"
docker build --platform linux/arm64 --target runtime -t ndn-stream-lab:local -f Dockerfile "$stage"
if [[ ${1:-} = --on-device ]]; then
  docker build --platform linux/arm64 --target inference -t ndn-stream-lab:models -f Dockerfile "$stage"
fi
