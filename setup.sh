#!/bin/sh
# Keep all executables, native extensions and npm dependencies local to these checkouts.
set -eu
cd "$(dirname "$0")"
mkdir -p .build/bin
if [ ! -x .venv/bin/python ]; then
    uv venv --python 3.14 .venv
fi
uv pip install --python .venv/bin/python -r requirements.txt
npm ci --ignore-scripts --no-audit --no-fund
../ndn-svs-rs/build-bindings.sh "$PWD/.venv/bin/python"
cargo build --locked --manifest-path ../ndn-mcp-rs/Cargo.toml --target-dir ../ndn-mcp-rs/target
cargo build --locked --manifest-path ../ndn-repo-rs/Cargo.toml --target-dir ../ndn-repo-rs/target
rev=c269ab623a92e8bee759a8b8e88655d14acd6ba1
if [ ! -d .build/ndnd ]; then
    git clone --quiet --no-checkout https://github.com/named-data/ndnd.git .build/ndnd
    git -C .build/ndnd checkout --quiet --detach "$rev"
fi
(
    cd .build/ndnd
    if [ "$(git rev-parse HEAD)" != "$rev" ] || [ -n "$(git status --porcelain)" ]; then
        echo 'Expected an unmodified pinned NDNd checkout under .build/ndnd' >&2
        exit 1
    fi
    CGO_ENABLED=0 go build -mod=readonly -ldflags "-X github.com/named-data/ndnd/std/utils.NDNdVersion=$rev" -o ../bin/ndnd ./cmd/ndnd
)
cargo build --locked --manifest-path ../ndn-svs-rs/Cargo.toml --target-dir ../ndn-svs-rs/target --features unix-client --bin ndn-peer
cp ../ndn-svs-rs/target/debug/ndn-peer .build/bin/ndn-peer
cargo build --locked --manifest-path ../ndn-svs-rs/Cargo.toml --target-dir ../ndn-svs-rs/target -p ndn-agent
cp ../ndn-svs-rs/target/debug/ndn-agent .build/bin/ndn-agent
