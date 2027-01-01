"""Two independent indexes on the Mac and a disposable Linux container, over live NDNd."""

import argparse
import asyncio
import json
import secrets
import tempfile
from pathlib import Path

import ndn_core

from agent_trial import CLI, START, WORKER, client, execute, local_node
from container_lab import command, endpoint, site
from forwarder import isolated_forwarder
from mesh import child, link, receive, send
from scale_trial import fixture
from semantic_trial import MODEL
from verify_auth import TrialVerifier

QUESTION = "Where can I get new car tires?"
REMOTE = "Vehicle service"
LOCAL = "Harbor operations"
COUNT = 4096


def provision(home, container, root, sock, remote, hardware):
    def host(op, *args, body=None):
        return json.loads(execute([CLI, op, home, *args], body, timeout=90))

    def guest(op, *args, body=None):
        return json.loads(execute(command(container, CLI, op, WORKER, *args), body, timeout=90))

    me = host("init-hardware" if hardware else "init", "reviewer", root)
    peer = guest("init", "analyst", root)
    mine = host("auth-init")
    theirs = guest("auth-init")
    host("semantic", MODEL)
    guest("semantic", ".build/potion")
    me.update(
        socket=sock,
        peers={
            "analyst": {"public_key": peer["public_key"], "recipient": guest("recipient"), "search": True}
        },
    )
    peer.update(
        socket=remote,
        peers={
            "reviewer": {"public_key": me["public_key"], "recipient": host("recipient"), "serve_index": True}
        },
    )
    me["peers"]["analyst"]["ml_dsa_root"] = theirs["root_pin"]
    peer["peers"]["reviewer"]["ml_dsa_root"] = mine["root_pin"]
    (home / "agent.json").write_text(json.dumps(me))

    def access(allowed):
        peer["peers"]["reviewer"]["serve_index"] = allowed
        execute(
            command(
                container,
                "python3",
                "-c",
                "import sys,os;open('/tmp/next','w').write(sys.stdin.read());os.replace('/tmp/next','/tmp/analyst/agent.json')",
            ),
            json.dumps(peer),
        )

    access(True)
    host("init-index")
    guest("init-index")
    guest("remember", "Confidential schedule", body="Private shift begins at midnight.")
    guest("archive", body=json.dumps({"topic": "Payroll records", "text": "Private payroll archive."}))

    def batch(start, special):
        rows = [fixture(i) for i in range(start, start + COUNT - len(special))] + special
        return "".join(json.dumps({"topic": title, "text": body}) + "\n" for title, body in rows)

    local = host(
        "archive",
        body=batch(
            0,
            [
                (LOCAL, "Inspect mooring lines before departure."),
                ("Radio checklist", "The dock crew uses channel six."),
            ],
        ),
    )
    shared = guest(
        "contribute",
        body=batch(
            COUNT,
            [
                (REMOTE, "Replace worn automobile tyres at the garage."),
                ("Radio checklist", "The rescue crew uses channel eight."),
                ("Operations manuals", "A " * 945),
                ("Operations manuals", "B " * 945),
            ],
        ),
    )
    assert local["added"] == shared["added"] == COUNT
    source = guest("contributions", REMOTE)["evidence"][0]
    assert source["topic"] == REMOTE
    pins = {
        "reviewer": (me["public_key"], mine["root_pin"]),
        "analyst": (peer["public_key"], theirs["root_pin"]),
    }
    return access, source, TrialVerifier(root, pins), mine["root_protection"]


def validate_schema(messages, tools):
    import hashlib

    from jsonschema import Draft202012Validator

    from check_schema import METHODS, SCHEMA_SHA256

    raw = Path(__file__).parent.joinpath(".build/schema.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != SCHEMA_SHA256:
        raise ValueError("unexpected protocol schema")
    schema = json.loads(raw)
    by_name = {tool["name"]: tool for tool in tools}
    for req, reply in zip(messages[::2], messages[1::2], strict=True):
        method = METHODS[req["method"]]
        for row, suffix in [(req, "Request"), (reply, "ResultResponse")]:
            Draft202012Validator({**schema, "$ref": f"#/$defs/{method}{suffix}"}).validate(row)
        if req["method"] == "tools/call":
            tool = by_name[req["params"]["name"]]
            Draft202012Validator(tool["inputSchema"]).validate(req["params"]["arguments"])
            Draft202012Validator(tool["outputSchema"]).validate(reply["result"]["structuredContent"])


async def run(home, container, sock, root, guest, remote, hardware, check_schema):
    access, source, verifier, root_protection = await asyncio.to_thread(
        provision, home, container, root, sock, remote, hardware
    )
    agent = ndn_core.Agent(home)
    assert not agent.prepare(QUESTION)["evidence"]

    async def search(task):
        return await asyncio.to_thread(agent.federated, task)

    async with child(command(container, "python3", "-c", START), "stop") as worker:
        assert await asyncio.wait_for(worker.stdout.readline(), 10) == b"ready\n"
        await send(guest, '{"op":"route"}')
        assert (await receive(guest))["ready"]
        async with link(sock, root, guest, endpoint(container)) as session:
            session["host"].observer = verifier.observe
            messages = []
            async with client(home, messages) as mcp:
                tools = (await mcp.request("tools/list"))["result"]["tools"]
                (tool,) = [t for t in tools if t["name"] == "ndn_federated"]
                assert tool["annotations"]["openWorldHint"] and tool["annotations"]["readOnlyHint"]
                assert not (await mcp.call("ndn_prepare", query=QUESTION))["evidence"]
                result = await mcp.call("ndn_federated", query=QUESTION)
                assert result["responded"] == ["analyst"] and not result["unavailable"], result
                if check_schema:
                    validate_schema(messages, tools)
                hit = result["context"]["evidence"][0]
                assert hit == {**source, "terms": "federated-read"}
                assert (await search(QUESTION))["context"]["evidence"][0] == hit
                node = await asyncio.to_thread(local_node, home, "federated", QUESTION)
                assert node["context"]["evidence"][0] == hit
                # A new signing generation on each endpoint must work without a service restart.
                before = json.loads(execute([CLI, "auth-status", home]))
                after = json.loads(execute([CLI, "auth-rotate", home]))
                remote_key = json.loads(execute(command(container, CLI, "auth-rotate", WORKER)))
                assert after["generation"] == before["generation"] + 1 and remote_key["generation"] == 2
                assert after["key_id"] != before["key_id"] and after["root_pin"] == before["root_pin"]
                combined = await search("Radio checklist")
                assert {h["author"] for h in combined["context"]["evidence"]} == {"reviewer", "analyst"}
                partial = await search("Operations manuals")
                # The publisher can fit only one of its two long manuals in the reply.
                # The local archive independently matches "operations" in its harbor note.
                assert partial["responded"] == partial["truncated"] == ["analyst"]
                assert not partial["unavailable"]
                assert [(h["author"], h["topic"]) for h in partial["context"]["evidence"]] == [
                    ("analyst", "Operations manuals"),
                    ("reviewer", LOCAL),
                ]
                assert partial["context"]["text_bytes"] <= 4096
                for secret in ["Confidential schedule", "Payroll records"]:
                    res = await search(secret)
                    assert res["responded"] == ["analyst"] and all(
                        h["topic"] != secret for h in res["context"]["evidence"]
                    )
                await asyncio.to_thread(access, False)
                denied = await search(LOCAL)
                assert (
                    denied["unavailable"] == ["analyst"]
                    and denied["context"]["evidence"][0]["topic"] == LOCAL
                )
                await asyncio.to_thread(access, True)
                assert (await search(QUESTION))["context"]["evidence"][0] == hit
                await asyncio.to_thread(execute, command(container, CLI, "uncontribute", WORKER, hit["id"]))
                withdrawn = await search(QUESTION)
                assert withdrawn["responded"] == ["analyst"]
                assert not any(h["id"] == hit["id"] for h in withdrawn["context"]["evidence"])
        offline = await search(LOCAL)
        assert offline["unavailable"] == ["analyst"] and offline["context"]["evidence"][0]["topic"] == LOCAL
        assert not ndn_core.Agent(home).prepare(QUESTION)["evidence"]
        assert agent.index_stats()["records"] == COUNT
        return {
            "wireCheck": verifier.verify(),
            "readerSigningRoot": root_protection,
            "readerKey": json.loads(execute([CLI, "vault-status", home])),
            "sites": ["macOS", "ARM64 Linux container on the same Mac"],
            "transport": "two NDNd forwarders over a mutually authenticated TLS relay",
            "envelope": "ML-KEM-1024 / AES-256-GCM",
            "packetSignature": "Ed25519",
            "liveAuthentication": "ML-DSA-87",
            "rotatedGenerations": [after["generation"], remote_key["generation"]],
            "records": {"local": COUNT, "remoteContributions": COUNT},
            "bindings": ["Python", "Node.js", "stateless MCP"],
            "query": QUESTION,
            "first": hit["topic"],
            "publisherDigestMatched": True,
            "oversizeReplyReported": True,
            "schemaMessagesVerified": len(messages) if check_schema else 0,
            "combinedAuthors": sorted({h["author"] for h in combined["context"]["evidence"]}),
            "privateActiveAndArchivedExcluded": True,
            "livePolicyRemovalAndRestore": True,
            "withdrawalVerified": True,
            "offlineLocalResult": LOCAL,
            "noImplicitImport": True,
            "traffic": session["host"],
        }


async def main(hardware, check_schema):
    root = "/lab/" + secrets.token_hex(12)
    with tempfile.TemporaryDirectory() as tmp, site() as container, isolated_forwarder() as sock:
        async with child(command(container, "python3", "mesh_site.py", root), '{"op":"stop"}') as guest:
            remote = (await asyncio.wait_for(receive(guest), 10))["socket"]
            return await run(
                Path(tmp) / "reviewer", container, sock, root, guest, remote, hardware, check_schema
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hardware", action="store_true", help="Use an Enclave-backed Mac reader")
    parser.add_argument("--check-schema", action="store_true", help="Validate the MCP 2026-07-28 transcript")
    args = parser.parse_args()
    print(json.dumps(asyncio.run(main(args.hardware, args.check_schema)), indent=2))
