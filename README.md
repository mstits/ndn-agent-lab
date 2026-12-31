# Two agents on a live NDN forwarder

The Python reviewer and Node.js analyst run as separate processes. They exchange signed packets through a private instance of [NDNd](https://github.com/named-data/ndnd/tree/c269ab623a92e8bee759a8b8e88655d14acd6ba1). Both call [the native Rust core](../ndn-svs-rs/README.md). After they exit, [the Rust MCP server](../ndn-mcp-rs/README.md) retrieves their report and decision from the forwarder's content store. See a [recorded on-device run](evidence/on-device.json).

## Reproduce

Keep the four checkouts side by side. The build needs Git, Rust, Go 1.25 or newer, Python 3.14 via uv, Node and npm. The tested environment is Apple Silicon macOS with Rust 1.95, Go 1.27 and Node 24.24. Use Node 24.12 or later in the 24 series to match the NDNts engine range.

```sh
./setup.sh
./check.sh
.venv/bin/python live.py --on-device
```

The setup downloads dependencies, builds the native modules, installs the Python extension into this project's virtual environment and builds the pinned forwarder and Rust MCP binaries. The checks include a repeatable rules-based run. To run that exchange by itself, use `.venv/bin/python live.py`.

The optional `--on-device` run needs Swift and Apple Foundation Models enabled on a compatible Mac. It was tested with macOS 27.3 and Swift 6.4. It compiles [LocalChoice.swift](LocalChoice.swift) on demand. The two agents use separate on-device model sessions. They provide only synthetic numbers, a role and an enumerated recommendation. If the model is unavailable this option fails explicitly. No cloud credentials are needed.

## Replay without the agents

The [saved snapshot](evidence/snapshot/catalog.json) contains public key pins, exact packet digests and two original signed packets. No private key is stored. The replay starts a fresh NDNd and a [Rust repository](../ndn-repo-rs/README.md) and retrieves both through stateless MCP.

```sh
.venv/bin/python live.py --restore evidence/snapshot
```

Use `--save NEW_DIRECTORY` on a live run to keep another snapshot. The default run uses temporary storage. Protect the catalog independently when relying on a real publisher identity. The lab trusts local bootstrap and uses a new namespace and fresh keys each time.

## What crosses the network

1. The launcher starts one stock NDNd on a Unix socket in a private temporary directory. TCP, UDP, multicast, WebSocket and HTTP/3 listeners are disabled. It shares a random namespace and exchanges public keys through local pipes. Private keys stay with the producers.
2. The [reviewer](reviewer.py) publishes a signed SVS v3 vector and three synthetic latency samples in two bootstrap epochs. The [analyst](analyst.mjs) fetches the vector, verifies it and asks Rust for missing ranges. It limits a batch to eight records and fetches the exact publication names. The two hosts use python-ndn and NDNts for routing and socket I/O.
3. The analyst returns a signed report containing hashes of the input packets, the maximum latency, the threshold classification and its advice. The reviewer checks the hashes and recomputes the classification before accepting the report. Its signed decision names the precise report by digest. The analyst verifies that decision. A recommendation is advisory. The host enforces monitoring at or below 100 ms and requires a further check above it. No action is executed.
4. Both processes exit. The launcher writes the exact names, pins and packet hashes into a temporary MCP policy. A Rust client checks discovery and access control. It starts fresh Rust servers for the report tool call and decision resource read. Both contact NDNd and verify cached evidence. The launcher checks the forwarder counters. A separate Rust process fetches and verifies both original Data packets and saves them to disk. The first forwarder shuts down.
5. A second NDNd starts with an empty content store. The repository reloads the snapshot and verifies the signatures and packet hashes before serving. The launcher installs routes to its face and repeats the MCP audit. It requires two observed repository replies. All subprocesses stop at the end of the test.

The two epoch histories form a synthetic snapshot. This test does not restart the publisher mid-run, implement full SVS synchronization or join the public testbed. The cache has a 60-second freshness window. The snapshot covers the signed report and decision. It omits raw inputs and live Sync state. Certificate lifecycle management and public deployment remain open work.

## Additional checks

`.venv/bin/python demo.py` runs the original offline replay and restart fixture. The [inbox](inbox.py) advances a checkpoint only after it verifies a complete batch. Its state lasts for the life of the process.

For an independent check against the [published MCP schema](https://modelcontextprotocol.io/specification/2026-07-28/schema), run the following commands after setup. The verifier checks the schema hash, captures synthetic traffic in a temporary file and validates the Rust client's requests and the Rust server's responses. Python's JSON Schema library is used for this optional test only.

```sh
curl -fsSL https://raw.githubusercontent.com/modelcontextprotocol/modelcontextprotocol/main/schema/2026-07-28/schema.json -o .build/schema.json
uv pip install --python .venv/bin/python jsonschema==4.26.0
.venv/bin/python check_schema.py
```
