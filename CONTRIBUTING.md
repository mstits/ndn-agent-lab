# Contributing to the NDN agent lab

Start with a behavior you can reproduce in a disposable profile. A useful change makes it easier to retrieve the right evidence, inspect why it was chosen, or say when a source is unavailable. Use synthetic data in patches. Send sensitive findings through the [private reporting channel](SECURITY.md).

## First run

With access to the sibling repositories and the [build tools](README.md#run-on-a-mac), run these from the lab checkout.

```sh
./install --with-sdk
./agent demo
./agent tools
./check.sh
```

The installer reuses existing sibling checkouts. Check their revisions when comparing results across machines. The default demo writes only to a temporary directory. The installer creates a persistent profile in `.private-agent`. Use `--profile /absolute/private/path` for isolation. Keep all experiments synthetic. Never commit a profile, a key, a production prompt, a raw trace or a model cache.

## Where a change belongs

| Area | Start here | Reproduce |
| --- | --- | --- |
| Ranking and abstention | [Rust ranker](https://github.com/mstits/ndn-svs-rs/blob/main/crates/agent/src/semantic.rs), [questions](retrieval_trial.py) | `python3 retrieval_trial.py --archive --followup` |
| Archive ingestion, crash recovery and scale | [Index](https://github.com/mstits/ndn-svs-rs/blob/main/crates/agent/src/index.rs), [generator](scale_trial.py) | `python3 scale_trial.py --records 10000` |
| Federation and policy changes | [NDN exchange](https://github.com/mstits/ndn-svs-rs/blob/main/crates/agent/src/federation.rs), [two-site trial](federated_trial.py) | `./setup-container.sh && ./check-container.sh` |
| Runtime context | [Python](frameworks/ndn_memory.py), [Node](frameworks/memory.mjs) | `./check-frameworks.sh` |
| MCP tool visibility and inputs | [Rust server](https://github.com/mstits/ndn-mcp-rs/blob/main/src/agent.rs), [policy tests](test_agents.py) | `.venv/bin/python -m unittest test_agents` |
| Vault migration and protection | [Security model](https://github.com/mstits/ndn-svs-rs/blob/main/SECURITY.md), [installation checks](check_install.py) | `python3 check_install.py --hardware` |
| Historical packet recovery | [Repository](https://github.com/mstits/ndn-repo-rs), [replay](live.py) | `.venv/bin/python live.py --restore evidence/two-machines-snapshot` |

Rebuild native bindings after changing Rust with `./setup.sh`. Run `./setup-container.sh` again after changing Linux code. The container suite needs Docker on Apple Silicon. Hardware checks require a compatible Mac and developer tools. Use `python3 check_install.py` for the software path. For an offline upgrade test, pass the previous CLI binary to `python3 check_upgrade.py`.

## Review and extend the experiments

- Run `python3 check_terms.py` to exercise encrypted term blocks and deletion in both indexes. Run [the public review fixture](https://github.com/mstits/ndn-agent-security-review) for the protocol in isolation. Use `python3 check_rotation.py` after the lab install to exercise live expiry and concurrent reopening. Run `.venv/bin/python federated_trial.py --check-schema` after building the Linux container for an independent wire check.
- Reproduce the [FiQA results](README.md#retrieval-beyond-authored-examples) before proposing retrieval changes. Keep the development split separate. Report the query count and the same reference and byte limits alongside any new result.
- Run `.venv/bin/python runtime_trial.py` after changing model hooks. Test an unapproved model and a second request without evidence. The runtime tests use mock models.

## Good first investigations

1. **Separate nearby meanings.** Read the [misses](evidence/retrieval.json). Add independently written questions about a new domain and include unrelated questions that share vocabulary. Measure top one, top three, wrong first results and correct abstentions. Keep the original baseline and record every miss. Avoid special cases keyed to a fixture phrase.
2. **Exercise partial coverage.** Extend the current large-reply case to two publishers. Check the packet budget and per-peer `truncated` field. Confirm that a disconnected peer appears in `unavailable` and that no remote note appears in a later local lookup.
3. **Add a runtime adapter.** Preserve URI, author, digest and untrusted text separately from instructions. Test a hit followed by a miss, provider approval and exclusion of private imports. Keep external disclosure and writes behind host permission.
4. **Reproduce across physical hosts.** The [current result](evidence/federated.json) uses a Linux container on the same Mac. A true two-device run should document the independent machines, clock tolerance, pin exchange and reconnect behavior. Use only authorized hosts and a private network.

## Review checklist

- Describe the user-visible change, any policy or on-disk format changes and how older clients behave.
- Include one successful operation and one denial, failure or empty result. If a packet changes, verify its signature, exact name and handling after a restart.
- List the actual commands run, relevant operating systems and remaining gaps. Distinguish mock model calls from live network traffic.
- Keep the source and public test evidence separate from local credentials. Check `git diff --check` and review the staged files. Update the [installer pins](install) only after the corresponding sibling commits are available.
- For a security concern, contact the repository owner privately with a synthetic reproduction and the affected revision.
