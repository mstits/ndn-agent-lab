#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ $(uname -ms) != "Darwin arm64" || ! -x .build/bin/ndnd || ! -d node_modules ]]; then
  echo "Run ./setup.sh on Apple Silicon first" >&2
  exit 1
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
# Cross-compile the bundled SQLite library with the same libc target as Rust.
cat > .build/linux-cc <<'CC'
#!/bin/bash
set -eu
args=()
for arg in "$@"; do
  [[ "$arg" == --target=aarch64-unknown-linux-gnu ]] || args+=("$arg")
done
exec "$(dirname "$0")/linux-link" "${args[@]}"
CC
chmod +x .build/linux-cc
export CC_aarch64_unknown_linux_gnu="$PWD/.build/linux-cc"
cat > .build/linux-ar <<'ARCHIVE'
#!/bin/sh
exec "$(dirname "$0")/zig/ziglang/zig" ar "$@"
ARCHIVE
chmod +x .build/linux-ar
export AR_aarch64_unknown_linux_gnu="$PWD/.build/linux-ar"
CARGO_TARGET_AARCH64_UNKNOWN_LINUX_GNU_LINKER="$PWD/.build/linux-link" \
  cargo build --release --locked --manifest-path ../ndn-svs-rs/Cargo.toml \
    --target-dir ../ndn-svs-rs/target --target aarch64-unknown-linux-gnu -p ndn-core-node
cp ../ndn-svs-rs/target/aarch64-unknown-linux-gnu/release/libndn_core_node.so .build/vm-bin/ndn.node

CARGO_TARGET_AARCH64_UNKNOWN_LINUX_GNU_LINKER="$PWD/.build/linux-link" \
  cargo build --release --locked --manifest-path ../ndn-svs-rs/Cargo.toml \
    --target-dir ../ndn-svs-rs/target --target aarch64-unknown-linux-gnu --features unix-client --bin ndn-peer
cp ../ndn-svs-rs/target/aarch64-unknown-linux-gnu/release/ndn-peer .build/vm-bin/ndn-peer

CARGO_TARGET_AARCH64_UNKNOWN_LINUX_GNU_LINKER="$PWD/.build/linux-link" \
  cargo build --release --locked --manifest-path ../ndn-svs-rs/Cargo.toml \
    --target-dir ../ndn-svs-rs/target --target aarch64-unknown-linux-gnu -p ndn-agent
cp ../ndn-svs-rs/target/aarch64-unknown-linux-gnu/release/ndn-agent .build/vm-bin/ndn-agent
