#!/bin/bash
# Build the Linux analyst for an isolated Apple Silicon OrbStack guest.
set -euo pipefail
cd "$(dirname "$0")"
machine=ndn-lab
case "${1:-}" in
  ""|--on-device) ;;
  *) echo "usage: $0 [--on-device]" >&2; exit 2 ;;
esac
if [[ $(uname -ms) != "Darwin arm64" || ! -x .build/bin/ndnd || ! -d node_modules ]]; then
  echo "Run ./setup.sh on Apple Silicon first" >&2
  exit 1
fi
if ! orbctl list -q | grep -Fxq "$machine"; then
  orbctl create --isolated --cpus 4 --memory 4G --disk 7G ubuntu:24.04 "$machine"
fi
orbctl list -f json | .venv/bin/python -c '
import json, sys
vm = next(m for m in json.load(sys.stdin) if m["name"] == sys.argv[1])
if not vm["config"]["isolated"] or vm["image"]["arch"] != "arm64" or vm["image"]["version"] != "noble":
    raise SystemExit("Expected an isolated Ubuntu 24.04 ARM64 guest")
' "$machine"
if ! orbctl list -rq | grep -Fxq "$machine"; then
  orbctl start "$machine"
fi
guest=(orb -m "$machine" -w /)
if ! "${guest[@]}" sh -ec 'for tool in openssl python3 curl; do command -v "$tool" >/dev/null; done'; then
  "${guest[@]}" -u root sh -ec 'apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends openssl python3 curl ca-certificates'
fi

./build-linux.sh

# Only the Linux runtime, dependency tree and selected application files cross the VM boundary.
"${guest[@]}" sh -ec 'cd "$HOME"; mkdir -p ndn-lab/ndn-agent-lab/.build/bin ndn-lab/ndn-svs-rs/bindings/node'
tar --no-xattrs -cf - -C .build/vm-bin ndnd node ndn.node | \
  "${guest[@]}" sh -ec 'cd "$HOME/ndn-lab/ndn-agent-lab/.build/bin"; tar -xf -; mv ndn.node ../../../ndn-svs-rs/bindings/node/ndn.node'
tar --no-xattrs -cf - node_modules package.json analyst.mjs register.mjs forwarder.py machines.py sync-peer.mjs | \
  "${guest[@]}" sh -ec 'cd "$HOME/ndn-lab/ndn-agent-lab"; tar -xf -'
"${guest[@]}" sh -ec 'cd "$HOME/ndn-lab/ndn-svs-rs/bindings/node"; cat > package.json' < ../ndn-svs-rs/bindings/node/package.json
if [[ ${1:-} = --on-device ]]; then
  "${guest[@]}" sh -ec 'cd "$HOME/ndn-lab/ndn-agent-lab"; cat > .build/bin/local-choice; chmod +x .build/bin/local-choice' <linux-choice
  "${guest[@]}" sh -ec 'cd "$HOME/ndn-lab/ndn-agent-lab"; sh' <install-model.sh
fi
