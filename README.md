# Two agents exchanging signed NDN Data

The Python reviewer runs on macOS. The JavaScript analyst runs either on the same Mac or in an isolated Ubuntu VM. Each uses native [Rust bindings](https://github.com/mstits/ndn-svs-rs) to verify peer identity, Sync announcements, evidence and delivery. The agents can use local models or deterministic rules.

[Recorded two-machine exchange](evidence/two-machines.json) · [Signed packet catalog](evidence/two-machines-snapshot/catalog.json) · [Single-Mac recording](evidence/on-device.json)

## Run on a Mac

Clone the four private repositories into one parent directory. Use a GitHub account that has access.

```sh
for repo in ndn-svs-rs ndn-agent-lab ndn-mcp-rs ndn-repo-rs; do
  gh repo clone "mstits/$repo"
done
cd ndn-agent-lab
./setup.sh
./check.sh
.venv/bin/python live.py --on-device
```

The build uses Git, Rust, Go 1.25 or newer, Python 3.14 via uv, Node and npm. The tested versions include Rust 1.95, Go 1.27 and Node 24.24. Use Node 24.12 or later in the 24 series to match the NDNts engine range. Setup builds the pinned [NDNd](https://github.com/named-data/ndnd/tree/c269ab623a92e8bee759a8b8e88655d14acd6ba1), both native modules, the [MCP tools](https://github.com/mstits/ndn-mcp-rs) and the [packet repository](https://github.com/mstits/ndn-repo-rs).

The default run uses rules. The optional `--on-device` mode compiles [LocalChoice.swift](LocalChoice.swift) and requires an eligible Mac with Apple Foundation Models enabled. On one Mac each agent gets a separate local model session. The tested Mac ran macOS 27.3 and Swift 6.4. Model failure ends the run.

## Run across macOS and Ubuntu

After setup, install OrbStack on Apple Silicon. The following commands create or reuse an isolated Ubuntu 24.04 ARM64 machine called `ndn-lab`. Setup uses four CPUs, 4 GiB of RAM and a 7 GiB disk limit when creating it. It installs the Rust cross target, a local Zig linker and the guest dependencies, then transfers a Linux build of the analyst, the Node runtime, its dependencies and NDNd. Rerun setup after changing the analyst or native module.

```sh
./setup-vm.sh
.venv/bin/python machines.py
```

For independent model inference on each OS, use the following variant. Ubuntu runs [Qwen2.5-0.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF) locally with [llama.cpp](https://github.com/ggml-org/llama.cpp/releases/tag/b13851). The script verifies both downloads against pinned hashes. The model and runtime stay in the guest. The Mac uses Apple Foundation Models. Neither agent needs a cloud API key.

```sh
./setup-vm.sh --on-device
.venv/bin/python machines.py --on-device
orbctl stop ndn-lab
```

Each OS runs a separate forwarder with native network listeners disabled. [The relay](machines.py) connects their private Unix faces over one mutually authenticated TLS 1.3 stream on the guest's private IP. Each endpoint generates an ephemeral certificate and key. The launcher provisions public certificates over OrbStack, installs static role routes and enables multicast forwarding for the Sync group. The byte counters cover the NDN stream in each direction before TLS framing. A successful run requires them to match. The guest listener closes after accepting the host. No forwarder or agent is left running.

## How a run works

1. A fresh authority signs two role grants valid for 120 seconds. Each process receives the shared namespace, public authority pin and its own grant. Peers fetch each other's grant at `/<run>/<role>/discover` over NDN. Rust checks the issuer, scope, action, expiry and key-derived producer prefix. The launcher checks the discovered identities against the enrolled keys.
2. The [reviewer](reviewer.py) announces three measurements spanning two synthetic epochs using [SVS v3](https://github.com/named-data/StateVectorSync/blob/main/Specification.md). A Sync Interest carries signed state in ApplicationParameters. The group uses a 1.25 s heartbeat with jitter and a 200 ms suppression period. There is no Sync acknowledgment. The [analyst](analyst.mjs) waits for an authorized vector, limits a batch to eight publications and fetches exact missing names.
3. The reviewer serves a signed manifest and three signed 4 KiB segments of synthetic observations. The analyst checks the segment names, FinalBlockId, sizes, signatures, reassembled SHA-256 and per-window maxima. It signs a report binding all three publication hashes and the observations digest.
4. The reviewer recomputes the classification and signs a decision bound to the report hash. Models see only numeric inputs and enumerated advice. Host policy permits monitoring up to 100 ms and requires a follow-up above that threshold. No action executes. The analyst verifies the decision and signs a receipt bound to its hash. Both producers remain available until the reviewer verifies that receipt. Retransmissions preserve the pending Interest token and use fresh nonces.
5. The agents and any VM relay stop. Fresh Rust MCP server processes read the report and decision from the Mac's cache. The client checks access control, exact packet fingerprints and the increase in cache hits. The Rust repository captures those packets. The forwarder stops and an empty one starts. Both reads must then succeed through the disk repository with identical results.

The experiment uses separate OS environments on one computer and a private NDN network. A run has one sample publisher and one finite acquisition. The epochs simulate a restart. A common authority and fixed role names provide bootstrap trust. Open-ended peer discovery, certificate rotation and revocation, continuous multi-publisher Sync, and deployment on the public testbed remain future work.

## Reproduce delivery failures and replay the evidence

The [local stress run](evidence/stress-local.json) completed 100 exchanges and the [VM run](evidence/stress-machines.json) completed 10. One in ten delays the review by 1.8 seconds and deliberately withholds the first Sync announcement, the first reply for segment 1 and the first decision. The test checks retransmission counts and the signed receipt. Start the VM before the second command.

```sh
.venv/bin/python stress.py --runs 100
.venv/bin/python stress.py --machines --runs 10
NDN_LAB_DROP_FIRST_SYNC=1 NDN_LAB_DROP_FIRST_SEGMENT=1 NDN_LAB_DROP_FIRST_DECISION=1 \
  .venv/bin/python machines.py --on-device --save new-snapshot
.venv/bin/python live.py --restore evidence/two-machines-snapshot
```

The saved two-machine run includes the three deliberate drops. The analyst suggested monitoring a 144 ms peak. The reviewer requested another measurement. Replay needs only the Mac. Each snapshot stores the original report and decision plus the expected public pins and packet hashes. It omits secret keys, the receipt, input segments and live Sync state. Trust the catalog independently. The older single-Mac fixture remains available at `evidence/snapshot`.

## Additional checks

`.venv/bin/python demo.py` runs the original offline replay and restart fixture. The [inbox](inbox.py) advances a checkpoint only after it verifies a complete batch. Its state lasts for the life of the process.

For an independent check against the [published MCP schema](https://modelcontextprotocol.io/specification/2026-07-28/schema), run the following commands after setup. The verifier checks the schema hash, captures synthetic traffic in a temporary file and validates the Rust client's requests and the Rust server's responses. Python's JSON Schema library is used for this optional test only.

```sh
curl -fsSL https://raw.githubusercontent.com/modelcontextprotocol/modelcontextprotocol/main/schema/2026-07-28/schema.json -o .build/schema.json
uv pip install --python .venv/bin/python jsonschema==4.26.0
.venv/bin/python check_schema.py
```
