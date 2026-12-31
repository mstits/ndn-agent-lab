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

mkdir -p .build/vm-bin .build/linux-node
(
  cd .build/linux-node
  archive=node-linux-arm64-24.24.0.tgz
  if [[ ! -f "$archive" ]]; then
    npm pack --ignore-scripts --silent node-linux-arm64@24.24.0
  fi
  echo "0d3ea9c292fb3bb66eac4ab36ae3faf70f195c352874fff273b9cbaa8f91cdf8  $archive" | shasum -a 256 -c -
  tar -xzf "$archive" package/bin/node
  cp package/bin/node ../vm-bin/node
)
(
  cd .build/ndnd
  rev=c269ab623a92e8bee759a8b8e88655d14acd6ba1
  [[ $(git rev-parse HEAD) = "$rev" && -z $(git status --porcelain) ]]
  GOOS=linux GOARCH=arm64 CGO_ENABLED=0 go build -mod=readonly \
    -ldflags "-X github.com/named-data/ndnd/std/utils.NDNdVersion=$rev" -o ../vm-bin/ndnd ./cmd/ndnd
)
rustup target add aarch64-unknown-linux-gnu
if [[ ! -x .build/zig/ziglang/zig ]]; then
  uv pip install --python .venv/bin/python --target .build/zig ziglang==0.14.1
fi
cat > .build/linux-link <<'LINK'
#!/bin/sh
exec "$(dirname "$0")/zig/ziglang/zig" cc -target aarch64-linux-gnu.2.35 "$@"
LINK
chmod +x .build/linux-link
CARGO_TARGET_AARCH64_UNKNOWN_LINUX_GNU_LINKER="$PWD/.build/linux-link" \
  cargo build --release --locked --manifest-path ../ndn-svs-rs/Cargo.toml \
    --target-dir ../ndn-svs-rs/target --target aarch64-unknown-linux-gnu -p ndn-core-node
cp ../ndn-svs-rs/target/aarch64-unknown-linux-gnu/release/libndn_core_node.so .build/vm-bin/ndn.node

# Only the Linux runtime, dependency tree and selected application files cross the VM boundary.
"${guest[@]}" sh -ec 'cd "$HOME"; mkdir -p ndn-lab/ndn-agent-lab/.build/bin ndn-lab/ndn-svs-rs/bindings/node'
tar --no-xattrs -cf - -C .build/vm-bin ndnd node ndn.node | \
  "${guest[@]}" sh -ec 'cd "$HOME/ndn-lab/ndn-agent-lab/.build/bin"; tar -xf -; mv ndn.node ../../../ndn-svs-rs/bindings/node/ndn.node'
tar --no-xattrs -cf - node_modules package.json analyst.mjs forwarder.py machines.py sync-peer.mjs | \
  "${guest[@]}" sh -ec 'cd "$HOME/ndn-lab/ndn-agent-lab"; tar -xf -'
"${guest[@]}" sh -ec 'cd "$HOME/ndn-lab/ndn-svs-rs/bindings/node"; cat > package.json' < ../ndn-svs-rs/bindings/node/package.json
if [[ ${1:-} = --on-device ]]; then
  "${guest[@]}" sh -ec 'cd "$HOME/ndn-lab/ndn-agent-lab"; cat > .build/bin/local-choice; chmod +x .build/bin/local-choice' <linux-choice
  "${guest[@]}" sh <<'MODEL'
  set -eu
  cd "$HOME/ndn-lab/ndn-agent-lab/.build"
  get_verified() {
    if ! echo "$1  $2" | sha256sum --check --status 2>/dev/null; then
      curl --retry 2 --max-time 300 -fsSL "$3" -o "$2.tmp"
      echo "$1  $2.tmp" | sha256sum --check
      mv "$2.tmp" "$2"
    fi
  }
  get_verified 74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db model.gguf \
    https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/9217f5db79a29953eb74d5343926648285ec7e67/qwen2.5-0.5b-instruct-q4_k_m.gguf
  get_verified fd79e995f2f491b24bd142b9e4a306d7d90f58fab3b0cf20ab6451aa1ef100b2 llama.tar.gz \
    https://github.com/ggml-org/llama.cpp/releases/download/b13851/llama-b13851-bin-ubuntu-arm64.tar.gz
  mkdir -p llama
  tar -xzf llama.tar.gz -C llama --strip-components=1
MODEL
fi
