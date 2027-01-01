# Private agent memory and verified NDN handoffs

## Try it in one command

From this directory run the installer. It builds release binaries, installs a pinned local embedding model, protects the profile, initializes the disk index and verifies the MCP server. It leaves host settings alone.

```sh
./install
```

You need Python 3, Git, curl, a current Rust toolchain and a C compiler for bundled SQLite. When sibling source trees are missing, the installer uses an authenticated GitHub CLI to fetch the pinned private revisions. It preserves existing sibling checkouts. For a fresh checkout with access to the private repositories, use `gh repo clone mstits/ndn-agent-lab && ./ndn-agent-lab/install`.

On a supported Mac, `./install --device` also enrolls a Secure Enclave key to co-sign delegation grants. Use `./install --device --with-sdk` to include Python, Node, LangChain, the AI SDK and the local test forwarder. This option also needs the [full toolchain](#run-on-a-mac). Repeating installation preserves the profile and existing device reference. Use `--profile /absolute/private/directory` to select a different profile. No service runs in the background after installation.

```sh
./agent doctor
printf '%s\n' '{"topic":"Vehicle service","text":"Replace worn automobile tyres at the garage."}' | ./agent archive
./agent prepare 'Where can I get new car tires?'
```

For an isolated smoke test without an embedding model, container or forwarder, use `./agent demo`. It saves a signed note in a temporary profile, restarts the MCP process and verifies the original citation.

### Minimal local profile

For keyword search with the two Rust source checkouts already present, use these commands.

```sh
./agent init
./agent doctor
printf '%s' 'Check relay Delta before departure.' | ./agent remember 'Shift log'
./agent recall 'relay'
```

On a Mac with Swift and Apple Foundation Models available, let the model choose a read tool from the actual catalog. The output contains the selected operation and matching evidence with citations.

```sh
./agent ask 'What did the last shift log say to check before departure?'
```

`./agent init` creates a private, offline profile in `.private-agent` and prints a launch descriptor. It also saves that descriptor in `.private-agent/mcp.json`. Use the command and arguments in a host that supports [MCP 2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) over stdio. The launcher leaves host settings alone. Re-running init preserves existing memory. Use `--profile /absolute/directory` for another trust boundary. Never share or commit the directory. New profiles encrypt their state. The signing seed and vault identity live in the same directory with owner-only permissions. A process with full access can read the notes. Run `./agent protect` on an older profile before writing. This migrates the current file and leaves any old backup copies untouched.

The [local selection policy](routing.py) allows automatic local preparation, recall and discovery. The model receives tool names, descriptions and the question. Replies stay outside the selection prompt. Other MCP hosts must enforce their own permission settings. On a fresh profile the catalog contains prepare, recall and save. Use the [Rust profile guide](https://github.com/mstits/ndn-svs-rs#agent-memory-and-exchange) to enable trusted peers.

## Automatic context before a model call

Run these commands after `./agent init`. The first command downloads the three files of [potion-base-8M](https://huggingface.co/minishlab/potion-base-8M/tree/bf8b056651a2c21b8d2565580b8569da283cab23) into the ignored build directory. The installer and Rust loader check their sizes and SHA-256 digests. They total about 31 MB. Inference is local. Keep that directory available for any profile configured to use it.

```sh
./agent semantic
printf '%s' 'Replace worn automobile tyres at the garage.' | ./agent remember 'Vehicle service'
./agent prepare 'Where can I get new car tires?'
./agent run 'Where can I get new car tires?'
```

`prepare` works without a generative model. It asks the Rust MCP server for up to three locally verified records with a combined title and body budget of 4,096 UTF-8 bytes. It never imports on a miss. Without a configured embedding model it uses keywords. An unavailable configured model is an error. A process reuses loaded weights. Active notes and archive candidates are verified and reranked from their current contents. Similarity scores rank matches and have no interpretation as truth probabilities.

`run` performs this step automatically before asking Apple Foundation Models on an eligible Mac. It gives a tool-free session the question and numbered records. The host takes the citation from the selected original record. No match or invalid selection yields a null answer. A valid citation authenticates the source. Check the answer against it before acting. Questions on the command line may be visible in shell history.

The [small retrieval check](evidence/semantic.json) uses eight English paraphrases chosen to avoid exact word matches. Hybrid search put the intended note first in six cases and abstained on two, about food storage and preventing data loss. Keyword search matched zero. Both abstained on three unrelated questions. This fixture measures regression on these examples only.

## Persistent semantic index

The [Rust implementation](https://github.com/mstits/ndn-svs-rs#persistent-local-archive) keeps a bounded working set in the encrypted vault and an encrypted local archive in SQLite. The same `prepare` operation searches both. Use `./agent archive < notes.jsonl` for bulk ingestion, then `./agent index` to inspect counts. Each JSON line has a `topic` and `text`. The Node and Python bindings expose `archive(entries)` plus `indexStats()` and `index_stats()`, respectively. After 256 active memories, local saves spill into an initialized archive. Remote acquisitions, recipient-only transfers and listings stay in the bounded working set. Only the original owner may write the archive.

An initial search probes 12 of 128 clusters after training. A weak first pass without an exact title widens to the remaining encrypted pages. Results are approximate. The archive hides text and vectors but still exposes file sizes, clustering and repeated title tags. Keep the entire profile private. The data keys are wrapped by a vault identity stored in the same directory.

Run the [scale test](scale_trial.py) after installation. It uses a fresh temporary profile, signs and embeds every generated note and removes the database afterward. Reserve several GiB of free space. The [installer test](check_install.py) interrupts an 8,300-record import after the first 8,192 records commit. Replaying the stream adds only the 108 remaining records.

```sh
python3 scale_trial.py --records 2000000
python3 check_install.py --hardware
```

Omit `--hardware` on machines without Apple Secure Enclave support. The [scale run](evidence/scale.json) measures a synthetic maintenance log with eight hand-written notes mixed in. Each query launches a fresh release process. Filesystem caches may be warm. These timings include opening the profile, loading the local model and verifying citations. This is a small retrieval evaluation inside a large collection, with no claim about general-purpose accuracy.

The recorded Mac run stored 2,000,000 individually signed notes in 1.77 GB, including encrypted embeddings. Import took 358 seconds including input generation while other builds and tests were active. Eleven fresh-process queries took 199–1,228 ms with a median of 897 ms. Six of eight paraphrases returned the intended top result. The remaining two and all three unrelated questions returned no evidence. Three exact-title checks returned the expected signed packet, including a record at the end of the stream. Retrying a duplicate added nothing. Deleting one note removed it from subsequent search.

## Discovery and portable work history

`./agent find word-count` looks for a specific capability. The Rust CLI also provides `ndn-agent scout DIRECTORY word-count 15` for continuous discovery. Configure an approved directory and route as described in the [discovery guide](https://github.com/mstits/ndn-svs-rs#autonomous-discovery). A new reader in the lab knows only a broker. It verifies the signed referral and challenges the Linux worker directly. The returned service has `can_delegate: false`. Removing the broker makes the service disappear on the next poll. No trust settings change automatically.

Use `./agent device-pin` to display the enrolled public key. Distribute it independently to workers and reviewers. A pinned worker checks both the normal NDN signature and a Secure Enclave co-signature on the grant. This covers delegated work only. Packet signing and vault keys remain software keys. Possession of a public pin alone does not establish hardware provenance. See the [device and review guide](https://github.com/mstits/ndn-svs-rs#hardware-identity-and-portable-work-evidence).

An operator can export a time-limited review for one public-input job. A Linux auditor with independent reviewer and worker pins rechecks the original input, listing, grant, review and computation without permission to delegate. This test passes the bundle via stdin. Portable evidence has its own counts. Repeated evidence adds no credit. The test alters the bundle and withdraws reviewer trust to confirm rejection and exclusion.

## Handoff across two systems

After running the full Mac setup below, try the [end-to-end example](agent_trial.py) with Docker. Omit `--on-device` for the same protocol tests without model selection.

```sh
./setup-container.sh
.venv/bin/python agent_trial.py --on-device > handoff.json
```

The [recorded run](evidence/agents.json) contains synthetic data and the actual MCP transcript, including the decrypted test note. Never record real private notes in a transcript for sharing. The Linux Node client saved three notes and the operator published two free offers. The Mac requested a topic it had never seen. The Rust server fetched the analyst's signed directory, verified the approved reading and retained a citation. The worker then evaluated the original measurement under a two-minute grant. Retrying the job from Node returned the same result. A conflicting job, an attempt to delegate a private note and acquisition after withdrawal all failed. Python, Node and a new MCP server could retrieve the reading with both forwarders shut down. Removing the publisher from local trust hid the imported records.

The third note went to one recipient through an opaque NDN name. It stayed out of the signed catalog. After both forwarders exited, the Mac resolved the question about car tires against the Linux note about automobile tyres. The on-device answer cited the original Linux packet. The [framework test](frameworks/check.mjs) also checked that the private import was withheld by default. The local reviewer recomputed the latency job, and its per-skill history counted one verified input across both requests. All ten tools were exercised. To repeat this extended run, install the optional integrations below and add `--integrations --hardware` to the handoff command on an eligible Mac.

| Plain-language prompt | Local model selection | Host result |
| --- | --- | --- |
| What did the last shift log say to check before departure? | Recall | Retrieved a citation for the instruction to check relay Delta |
| Which specialists are available and what work can they do? | Discover | Found the analyst |
| Please remember for future shifts that the new checklist uses channel seven. | Remember | Withheld the write under the automatic read policy |
| What is 18 plus 24? | None | No tool call |

The model saw the available tools without a protocol-specific example or the expected choices. These four cases demonstrate routing on one device. The separate exchange tests explicitly exercise acquisition and delegation. Use `.venv/bin/python check_schema.py evidence/agents.json` after the optional schema setup below to validate the messages and all ten tools' inputs and successful outputs.

### Check the evidence independently

```sh
.venv/bin/python verify_handoff.py evidence/agents.json
```

The [offline verifier](verify_handoff.py) needs Python and the libraries in `requirements.txt`. It independently checks the original signed listing, measurement, grant and worker response using python-ndn and PyCryptodome. It reconstructs the response name from the grant and recomputes the recommendation. The recording defaults to its own public keys and namespace for reproducibility. Pass independently trusted `--root`, `--reviewer`, `--analyst` and, for a co-signed grant, `--device` values for an external audit. Protect the timestamps and identity bindings separately. Model tool choices, timing and delivery counters are observations outside those four packet signatures. The verifier also checks the P-256 signature when a device pin is supplied.

## Python and JavaScript

After full setup, both runtimes can use the same profile. Python methods are synchronous and release the interpreter lock during Rust processing. Node methods return promises.

```python
from ndn_core import Agent

agent = Agent(".private-agent")
record = agent.remember("Shift log", "Check relay Delta before departure.")
print(record["uri"], record["packet_sha256"])
```

```js
const { Agent } = require("../ndn-svs-rs/bindings/node")
const agent = new Agent(".private-agent")
agent.context("Shift log").then(result => console.log(result.memories))
```

`prepare(task)`, `reputation(agent)`, `receive(agent, handle)`, `read(id)`, `recall(query)`, `context(query)`, `discover()`, `acquire(agent, id)` and `delegate(agent, skill, id, job)` use the same arguments in both SDKs. Use `recall` for local-only search and `context` for local search with automatic import on a miss for explicitly approved topics. Treat signed text and responses as untrusted data.

### Native framework integrations

After `./setup.sh`, run the following commands. The final command also needs `./setup-container.sh` and a local Docker engine. Omit `--on-device` to skip the Apple model.

```sh
./setup-frameworks.sh
./check-frameworks.sh
.venv/bin/python agent_trial.py --integrations --on-device
```

[Python](frameworks/ndn_memory.py) and [JavaScript](frameworks/memory.mjs) provide LangChain retrievers and runnable pipelines. Both preserve the task separately from untrusted documents. The wrapper runs retrieval on every invocation. Use the Python example with `.venv/bin/python` in this directory.

```python
from frameworks.ndn_memory import with_memory
from langchain_core.runnables import RunnableLambda

def sources(row):
    return [doc.metadata["source"] for doc in row["evidence"]]

chain = with_memory(".private-agent", RunnableLambda(sources))
print(chain.invoke("Where can I get new car tires?"))
```

```js
import { NdnRetriever, withNdnMemory } from "./frameworks/memory.mjs"
const profile = ".private-agent"
const docs = await new NdnRetriever({ profile }).invoke("Where can I get new car tires?")
console.log(docs.map(doc => doc.metadata.source))

// Pass the returned model to generateText or streamText in the AI SDK.
export function attachMemory(model, approvedProviderName) {
  return withNdnMemory({ model, allowedProvider: approvedProviderName, profile })
}
```

The [AI SDK middleware](https://ai-sdk.dev/docs/ai-sdk-core/middleware) adds data to the final user turn and preserves system instructions. It skips non-user turns, empty text and tasks over 2,048 bytes. Its tests inspect the actual generation and streaming requests using a mock provider. The provider name is a configuration check. The host must control the model implementation, destination, tracing and callbacks. Attaching memory can disclose local notes to that provider. Use dedicated profiles and trusted consumers. Framework adapters exclude recipient-only imports unless explicitly enabled with `include_private_imports=True` or `includePrivateImports: true`. This filter applies to these adapters. A trusted local SDK or MCP client with profile access can read authorized imports directly.


## Other experiments

Three Rust publishers synchronize over a private link between macOS and a Linux container. The two-agent workflow pairs a Python reviewer on macOS with a JavaScript analyst on the Mac, in Docker or in an isolated Ubuntu VM. Each uses native [Rust bindings](https://github.com/mstits/ndn-svs-rs) to verify peer identity, Sync announcements, evidence and delivery. The agents can use local models or deterministic rules.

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

## Review a reading after the publisher goes offline

After the Mac setup, use a local Docker engine on Apple Silicon. The [recorded run](evidence/lifecycle.json) includes the signed packet fingerprint, offline model recommendation, crash counts, group changes and actual MCP messages. No external service or public NDN connection is required during the run.

```sh
./setup-container.sh
.venv/bin/python lifecycle.py --on-device > field.json
```

Omit `--on-device` for a deterministic recommendation. The two forwarders run on the same Mac, one inside a Linux container. [The launcher](lifecycle.py) and [MCP client](watch.py) exercise the following steps.

1. Kill the Mac reviewer with SIGKILL while Linux keeps publishing. Recover the journal and compare per-publisher counts and rolling digests after catch-up.
2. Enroll a candidate and confirm it remains inactive until signed admission. Reject a changed signature and a replay. Check that all three peers acquire the same history.
3. Subscribe to Linux data through the Rust server, check the restricted acknowledgment, read a new signed value, cancel and subscribe to the observer. The client uses MCP 2026-07-28 over stdio.
4. Stop the observer. Re-read the same packet over NDN, compare its fingerprint and check forwarder cache hits. Pass only three bounded synthetic latency values and a proposed follow-up to the optional local model. The host records the packet fingerprint alongside the recommendation. No action is executed.
5. Revoke the generation that signed the reading. The live server ends the subscription and denies reads even while a separate raw client can retrieve the same cached bytes. Remove the publisher, kill and restore the reviewer again, check that denial persists and verify the remaining publishers converge.

The recorded model reviewed 53, 53 and 144 ms and agreed with a proposal to repeat the measurement. This checks data availability, attribution and policy handling. It does not measure model quality. To validate the saved messages, install the optional schema tools below and run `.venv/bin/python check_schema.py evidence/lifecycle.json`.

### Verify a reading offline

A second reviewer can use [the independent verifier](verify_field.py) with only Python and the dependencies in `requirements.txt`. After setup, run the following command from the lab directory.

```sh
.venv/bin/python verify_field.py evidence/lifecycle.json
```

The recording contains the original Data packet, public signing certificate and three signed control packets. The verifier checks the names, signatures, certificate validity at the recorded read time, authority events and the match between signed measurements and reported model inputs. For a real handoff provide an independently trusted issuer key with `--anchor HEX` and protect the expected namespace, key span, read time and trace separately. The default trusts the lab pin in the file. The model recommendation and timing are test observations, outside the publisher's signature. The record proves no current authority after revocation.

The supervisor keeps each Mac peer's recovery secret in memory and uses a temporary state directory across child process restarts. It sends ordered authority-signed changes over local management pipes. This run covers process loss within a single bootstrap epoch. Full supervisor recovery, protected long-term secret storage, rollback-resistant backups and distributing revocations to disconnected nodes remain deployment work. The publisher's last sample and certificate must still be available from an NDN cache or replica.

## Continuous publishers and partitions

After `./setup.sh`, use a local Docker engine on Apple Silicon. The tested engine is OrbStack. These commands build the ARM64 Linux runtime and launch a private container on the same Mac.

```sh
./setup-container.sh
./check-container.sh
.venv/bin/python mesh.py --cycles 12 --span 3 --period-ms 80 --loss --save run.ndn > run.json
.venv/bin/python verify_mesh.py run.json run.ndn
```

Use a new path for each archive. For an interactive run, `.venv/bin/python mesh.py --follow` keeps all publishers running after the configured cuts. It prints a delivery matrix every five seconds. Stop it with Ctrl-C. To start with an uninterrupted link, add `--cycles 0`.

Two native Rust peers, reviewer and observer, share a Mac forwarder. A third Rust peer, analyst, connects to its own forwarder inside Docker. Each generates and signs independent synthetic observations. Each is also a subscriber. Python provisions roles, routes and the run authority, controls the experiment and checks results. Publication payloads and Sync announcements cross the link as NDN packets. The controller never forwards publications between sites.

The container runs as a non-root user with a read-only root filesystem, a private network and an ephemeral port published only on the Mac's loopback address. The launcher creates a new pair of mutually authenticated TLS identities per connection. It removes the container and network on exit. The image stays local for subsequent runs. No host directory or signing key is mounted.

### How to read the partition test

- Each cycle closes the live TLS stream and both forwarding faces. Both sides continue signing. A healthy local subscriber must make progress. A packet created earlier can finish delivery from cache. Announcing or delivering any remote sequence above its source's cutoff fails the test.
- Before each cut, publishers enroll a bounded reserve of fresh signing keys. The test fails if a publisher needs another issuer request during the outage. The separate lifecycle and telemetry pipes remain available. The partition affects the NDN link between forwarders.
- Each signing generation covers `--span` consecutive sequence numbers under one producer. The pinned issuer signs [NDN certificates](https://docs.named-data.net/NDN-packet-spec/current/certificate.html). Retired keys cannot authorize later publications. Consumers fetch the corresponding certificate over NDN to verify each missing packet within its original generation. A rotation drops the old private seed.
- The Rust peer tracks announced and verified sequences separately. It requests the next missing item per publisher, retries with a fresh nonce and commits only contiguous verified packets. With `--loss`, the Linux peer discards one publication reply after each reconnect. The retry must succeed.
- Catch-up time starts when both relays are ready. It ends when every replica has verified the missing range plus at least two newer publications from every source. The publishers continue producing during this measurement. Only the final comparison pauses them. All per-publisher packet digests, counts and certificate histories must agree with no pending fetches.

The [12-outage record](evidence/continuous.json) contains 595 unique publications and 199 active certificates across 13 links. All three replicas converged. Each reconnect included a lost reply. Catch-up took 767–972 ms in this run. Forced link removal can produce forwarder warnings about an unavailable face when replies are already in flight.

The [signed archive](evidence/continuous.ndn) holds consecutive original Data packets, including each used certificate before its generation's first publication. [The offline verifier](verify_mesh.py) uses python-ndn and PyCryptodome independently of the Rust codec. It checks the original signatures, key locators, issuer, names, generation boundaries, observation fields and ordered packet digests. The report supplies the trust anchor and recorded verification time. Protect the report separately for real use. Historical replay checks that recorded time, without granting current authority to expired keys.

```sh
.venv/bin/python verify_mesh.py evidence/continuous.json evidence/continuous.ndn
```

The partition benchmark keeps membership fixed for one bootstrap epoch. The per-run spool is temporary. A container has 128 MiB of scratch space. Continuous mode lasts until stopped or local resources run out. Keys are valid for one hour. The pre-issued reserve covers planned outages, and extended isolation can exhaust it. The separate lifecycle test above covers peer restart, revocation and membership changes on this private network.

## Two model-assisted agents on Docker

The two-agent workflow below is a separate application using the Python and Node bindings, role grants, a segmented transfer, and stateless MCP recovery. To run Qwen in the Linux container and Apple Foundation Models on the Mac, use the optional model image.

```sh
./setup-container.sh --on-device
.venv/bin/python machines.py --container --on-device
.venv/bin/python live.py --restore evidence/container-snapshot
```

The [recorded container exchange](evidence/container.json) includes the first announcement, middle segment reply and first decision being withheld. The model image contains a locally verified Qwen model and llama.cpp runtime. No model files are in this repository. For the rules-only variant, build the standard image and run `.venv/bin/python machines.py --container`. The [container stress run](evidence/stress-container.json) used `.venv/bin/python stress.py --container --runs 10` and passed all ten runs.

## Optional Ubuntu VM deployment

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

## How the two-agent application works

1. A fresh authority signs two role grants valid for 120 seconds. Each process receives the shared namespace, public authority pin and its own grant. Peers fetch each other's grant at `/<run>/<role>/discover` over NDN. Rust checks the issuer, scope, action, expiry and key-derived producer prefix. The launcher checks the discovered identities against the enrolled keys.
2. The [reviewer](reviewer.py) announces three measurements spanning two synthetic epochs using [SVS v3](https://github.com/named-data/StateVectorSync/blob/main/Specification.md). A Sync Interest carries signed state in ApplicationParameters. The group uses a 1.25 s heartbeat with jitter and a 200 ms suppression period. There is no Sync acknowledgment. The [analyst](analyst.mjs) waits for an authorized vector, limits a batch to eight publications and fetches exact missing names.
3. The reviewer serves a signed manifest and three signed 4 KiB segments of synthetic observations. The analyst checks the segment names, FinalBlockId, sizes, signatures, reassembled SHA-256 and per-window maxima. It signs a report binding all three publication hashes and the observations digest.
4. The reviewer recomputes the classification and signs a decision bound to the report hash. Models see only numeric inputs and enumerated advice. Host policy permits monitoring up to 100 ms and requires a follow-up above that threshold. No action executes. The analyst verifies the decision and signs a receipt bound to its hash. Both producers remain available until the reviewer verifies that receipt. Retransmissions preserve the pending Interest token and use fresh nonces.
5. The agents and any VM relay stop. Fresh Rust MCP server processes read the report and decision from the Mac's cache. The client checks access control, exact packet fingerprints and the increase in cache hits. The Rust repository captures those packets. The forwarder stops and an empty one starts. Both reads must then succeed through the disk repository with identical results.

The model-assisted run uses a single sample publisher with two simulated epochs. It retains its short-lived role grants. The continuous Rust peers above exercise the rotating NDN certificates. Both deployments use a private network on one Mac.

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
.venv/bin/python check_schema.py evidence/lifecycle.json
.venv/bin/python check_schema.py evidence/agents.json
```
