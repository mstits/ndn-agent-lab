"""Run a private agent handoff on macOS and ARM64 Linux. All measurements are synthetic."""
import argparse
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import secrets
import subprocess
import tempfile

import ndn_core
from container_lab import command, endpoint, site
from forwarder import ROOT, isolated_forwarder
from mesh import child, link, receive, send
from machines import faces, route
from verify_mesh import check
from verify_handoff import verify
from watch import META
from routing import select, automatic_call

CLI = ".build/bin/ndn-agent"
MCP = ROOT.parent / "ndn-mcp-rs/target/debug/ndn-mcp"
WORKER = "/tmp/analyst"
TOPIC = "Harbor latency"
NODE = "const {Agent}=require('../ndn-svs-rs/bindings/node');"
START = """import subprocess,sys
p=subprocess.Popen(['.build/bin/ndn-agent','serve','/tmp/analyst'])
try:
    sys.stdin.readline()
finally:
    p.terminate()
    p.wait()
"""


def execute(argv, body=None, timeout=15):
    return subprocess.check_output(argv, cwd=ROOT, input=body, text=True, timeout=timeout).strip()


# Pinned operations include two 8 s Interests, a proof fetch and local key work.
# Bound the outer test process separately from the protocol deadlines.
CLIENT_TIMEOUT = 45


def local_node(home, method, *args):
    js = NODE + "const [d,m,...a]=process.argv.slice(1);new Agent(d)[m](...a).then(v=>console.log(JSON.stringify(v)))"
    return json.loads(execute(["node", "-e", js, home, method, *args], timeout=CLIENT_TIMEOUT))


class Client:
    def __init__(self, proc, trace):
        self.proc, self.trace = proc, trace

    async def request(self, method, **params):
        number = len(self.trace) // 2 + 1
        req = {"id": number, "jsonrpc": "2.0", "method": method, "params": {"_meta": META, **params}}
        await send(self.proc, json.dumps(req))
        reply = await asyncio.wait_for(receive(self.proc), CLIENT_TIMEOUT)
        self.trace.extend([req, reply])
        check(reply["id"] == number, "MCP request id mismatch")
        return reply

    async def call(self, name, **arguments):
        reply = await self.request("tools/call", name=name, arguments=arguments)
        check("result" in reply and not reply["result"].get("isError"), f"failed {name} {reply}")
        return reply["result"]["structuredContent"]


@asynccontextmanager
async def client(home, trace):
    proc = await asyncio.create_subprocess_exec(MCP, "--agent", home, cwd=ROOT,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    try:
        yield Client(proc, trace)
    finally:
        proc.stdin.close()
        try:
            await asyncio.wait_for(proc.wait(), 5)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise
    check(proc.returncode == 0, "MCP failed")


def setup_profiles(home, root, sock, remote, container, hardware):
    me = json.loads(execute([CLI, "init", home, "reviewer", root]))
    seller = json.loads(execute(command(container, CLI, "init", WORKER, "analyst", root)))
    recipient = json.loads(execute([CLI, "recipient", home]))
    me.update(socket=sock, peers={"analyst": {"public_key": seller["public_key"], "catalog": True,
        "delegate": True, "receive": True, "auto_topics": [TOPIC]}})
    seller.update(socket=remote, publish=True, capabilities=["latency-review", "word-count"],
        peers={"reviewer": {"public_key": me["public_key"], "accept_jobs": True, "recipient": recipient}})
    me["peers"]["analyst"]["ml_dsa_root"] = json.loads(execute(command(container, CLI, "auth-init", WORKER)))["root_pin"]
    seller["peers"]["reviewer"]["ml_dsa_root"] = json.loads(execute([CLI, "auth-init", home]))["root_pin"]
    if hardware:
        pin = json.loads(execute([CLI, "device-init", home]))
        check(json.loads(execute([CLI, "device-init", home])) == pin, "device key changed")
        seller["peers"]["reviewer"]["device"] = pin
    (home / "agent.json").write_text(json.dumps(me))
    execute(command(container, "python3", "-c",
        "import sys;open('/tmp/analyst/agent.json','w').write(sys.stdin.read())"), json.dumps(seller))
    js = NODE + """const a=new Agent('/tmp/analyst');
    Promise.all([a.remember("Harbor latency","[53,53,144]"),a.remember("Site guide","Inspect the link before rebooting."),
                 a.remember("Vehicle service","Replace worn automobile tyres at the garage.")]).then(items=>console.log(JSON.stringify(items.map(i=>i.id))))"""
    ids = json.loads(execute(command(container, ".build/bin/node", "-e", js)))
    for key in ids[:2]:
        execute(command(container, CLI, "publish", WORKER, key, "600"))
    return ids


async def tool_selection(client, tools):
    # Do not send expected answers, tool-specific examples, secrets or memory
    # bodies to the model. Evaluate routing independently of operator permissions.
    cases = [("What did the last shift log say to check before departure?", "ndn_recall"),
             ("Which specialists are available and what work can they do?", "ndn_discover"),
             ("Please remember for future shifts that the new checklist uses channel seven.", "ndn_remember"),
             ("What is 18 plus 24?", "none")]
    choices = await asyncio.to_thread(select, tools, [q for q, _ in cases])
    answers = []
    for (question, expected), choice in zip(cases, choices, strict=True):
        selected = choice["tool"]
        row = {"question": question, "expected": expected, "selected": selected,
               "executed": False, "matched": selected == expected}
        # Routing is model-driven. Only these read-only operations are
        # enabled for automatic execution, regardless of the expected answer.
        call = automatic_call(choice, question, tools)
        if call:
            response = await client.call(selected, **call["arguments"])
            row["executed"] = True
            if selected in ("ndn_recall", "ndn_prepare"):
                row.update(query=call["arguments"]["query"],
                           citations=[item["uri"] for item in response.get("memories", response.get("evidence"))])
            else:
                row["agents"] = sorted(response["agents"])
        if not row["executed"] and selected != "none":
            row["reason"] = "outside automatic read permissions"
        answers.append(row)
    return {"engine": "Apple Foundation Models", "cases": answers,
            "matched": sum(row["matched"] for row in answers)}


async def online(home, trace, ids, container, on_device):
    async with client(home, trace) as c:
        info = (await c.request("server/discover"))["result"]
        check(info["supportedVersions"] == ["2026-07-28"], "wrong protocol")
        tools = (await c.request("tools/list"))["result"]["tools"]
        names = sorted(t["name"] for t in tools)
        check(names == ["ndn_acquire", "ndn_context", "ndn_delegate", "ndn_discover",
                        "ndn_find", "ndn_prepare", "ndn_recall", "ndn_receive", "ndn_remember", "ndn_reputation"], "unexpected tools")
        direct = await c.call("ndn_find", skill="latency-review")
        check(len(direct["services"]) == 1 and direct["services"][0]["can_delegate"], "approved specialist missing")
        memo = await c.call("ndn_remember", topic="Shift log", text="Check relay Delta before departure.")
        check(local_node(home, "read", memo["id"]) == memo, "Node could not verify MCP memory")
        check(not (await c.call("ndn_recall", query=TOPIC))["memories"], "expected a cold start")
        hit = (await c.call("ndn_context", query=TOPIC))["memories"][0]
        check(hit["id"] == ids[0] and hit["terms"] == "free-attribution-v1", "automatic import failed")
        catalog = await c.call("ndn_discover")
        card = catalog["agents"]["analyst"]
        check({o["id"] for o in card["offers"]} == set(ids[:2]), "incorrect listings")
        handle = json.loads(execute(command(container, CLI, "share", WORKER, ids[2], "reviewer", "600")))
        private = await c.call("ndn_receive", agent="analyst", handle=handle)
        check(private["id"] == ids[2] and private["terms"] == "private-recipient", "wrong recipient memory")
        prepared = await c.call("ndn_prepare", query="Vehicle service")
        check(prepared["evidence"] == [private], "encrypted context unavailable")
        after = (await c.call("ndn_discover"))["agents"]["analyst"]
        check({o["id"] for o in after["offers"]} == set(ids[:2]), "private transfer exposed")
        execute(command(container, CLI, "unshare", WORKER, handle))
        check((await c.call("ndn_reputation", agent="analyst"))["checked_jobs"] == 0, "unexpected history")
        guide = await c.call("ndn_acquire", agent="analyst", id=ids[1])
        check(guide["id"] == ids[1], "incorrect acquisition")
        job = dict(agent="analyst", skill="latency-review", id=hit["id"], job="sample-1")
        outcome = await c.call("ndn_delegate", **job)
        check(outcome["input_sha256"] == hit["packet_sha256"] and
              outcome["untrusted_result"] == {"over_limit": 1, "follow_up": "repeatMeasurement"},
              "wrong delegated result")
        denied = await c.request("tools/call", name="ndn_delegate", arguments={**job, "id": memo["id"]})
        check(denied["result"]["isError"], "private memory delegation accepted")
        denied = await c.request("tools/call", name="ndn_delegate", arguments={**job, "skill": "word-count"})
        check(denied["result"]["isError"], "conflicting job accepted")
        # Reopen the controller in a different runtime. No private notes, raw keys or
        # peer addresses are arguments of this call.
        replay = await asyncio.to_thread(local_node, home, "delegate", "analyst", "latency-review", ids[0], job["job"])
        check(replay == outcome, "job changed on retry")
        # Collect only the signed packets for the completed test job. This
        # audit runs after the NDN call and never supplies the agent with data.
        count = json.loads(execute(command(container, CLI, "result-count", WORKER)))
        check(count == 1, "expected one durable result")
        proof = json.loads(execute([CLI, "proof", home, job["job"]]))
        proof["reviewer"] = proof.pop("requester")
        proof["analyst"] = proof.pop("worker")
        history = await c.call("ndn_reputation", agent="analyst")
        check(history == dict(worker="analyst", checked_jobs=1, verified_inputs=1, disputed_inputs=0,
                              skills={"latency-review": {"verified_inputs": 1, "disputed_inputs": 0}}, ignored=0), "incorrect work history")
        execute(command(container, CLI, "withdraw", WORKER, ids[1]))
        updated = (await c.call("ndn_discover"))["agents"]["analyst"]
        check([o["id"] for o in updated["offers"]] == [ids[0]], "withdrawal not visible")
        denied = await c.request("tools/call", name="ndn_acquire", arguments={"agent": "analyst", "id": ids[1]})
        check(denied["result"]["isError"], "withdrawn listing acquired")
        routing = await tool_selection(c, tools) if on_device else None
        return {"routing": routing, "tools": names, "memory": hit, "capabilities": card["capabilities"],
                "offers": len(card["offers"]), "unlistedHidden": True, "withdrawalEnforced": True,
                "delegation": outcome, "reputation": history, "privateImport": private["id"],
                "storedResultsAfterRetry": count, "proof": proof,
                "conflictingJobDenied": True, "privateInputDenied": True}


async def referrals(home, root, sock, trace):
    # A separate consumer knows only a local directory's pin. The referred worker is in Linux.
    directory, consumer = home.parent / "directory", home.parent / "consumer"
    provider = json.loads(execute([CLI, "init", directory, "broker", root]))
    viewer = json.loads(execute([CLI, "init", consumer, "reader", root]))
    analyst = json.loads((home / "agent.json").read_text())["peers"]["analyst"]["public_key"]
    provider.update(socket=sock, peers={"analyst": {"public_key": analyst, "advertise": True}})
    viewer.update(socket=sock, peers={"broker": {"public_key": provider["public_key"], "directory": True}})
    (directory / "agent.json").write_text(json.dumps(provider))
    (consumer / "agent.json").write_text(json.dumps(viewer))
    before = faces(sock)
    server = await asyncio.create_subprocess_exec(CLI, "serve", directory, stdout=asyncio.subprocess.PIPE)
    try:
        check(await asyncio.wait_for(server.stdout.readline(), 5) == b"ready\n", "directory startup")
        route(sock, before, root + "/broker")
        async with client(consumer, trace) as c:
            listing = await c.call("ndn_find", skill="word-count")
        for found in [listing, await asyncio.to_thread(ndn_core.Agent(consumer).find, "word-count"),
                      await asyncio.to_thread(local_node, consumer, "find", "word-count")]:
            service, = found["services"]
            check(service["public_key"] == analyst and service["agent"] == "analyst"
                  and service["via"] == "broker" and not service["can_delegate"], "referral gained privileges")
        check(json.loads((consumer / "agent.json").read_text()) == viewer, "trust configuration changed")
        watcher = await asyncio.create_subprocess_exec(CLI, "scout", consumer, "word-count", "5",
                                                       stdout=asyncio.subprocess.PIPE)
        try:
            first = json.loads(await asyncio.wait_for(watcher.stdout.readline(), 10))
            check(first["services"][0]["agent"] == "analyst", "scout missed referral")
            viewer["peers"].clear()
            (consumer / "agent.json").write_text(json.dumps(viewer))
            after = json.loads(await asyncio.wait_for(watcher.stdout.readline(), 12))
            check(not after["services"], "scout retained a removed directory")
            check(not ndn_core.Agent(consumer).find("word-count")["services"], "revoked directory used")
            return {"found": listing["services"][0], "removedDirectoryEnforced": True,
                    "scoutChangeObserved": True}
        finally:
            if watcher.returncode is None:
                watcher.terminate()
            await watcher.wait()
    finally:
        server.terminate()
        await server.wait()


def portable_review(home, container, report):
    # Operator-selected export. The Linux observer has independent pins, no vault copy or network.
    proof = report["proof"]
    dest = "/tmp/auditor"
    cfg = json.loads(execute(command(container, CLI, "init", dest, "auditor", proof["root"])))
    cfg["peers"] = {"analyst": {"public_key": proof["analyst"], "catalog": True, "delegate": False},
                    "reviewer": {"public_key": proof["reviewer"], "reviews": True, "device": proof.get("device")}}
    def configure():
        execute(command(container, "python3", "-c",
            "import sys;open('/tmp/auditor/agent.json','w').write(sys.stdin.read())"), json.dumps(cfg))
    configure()
    bundle = execute([CLI, "export-review", home, "sample-1", "600"])
    check(report["privateImport"] not in bundle, "private memory in public-input review")
    cmd = command(container, CLI, "import-review", dest)
    history = json.loads(execute(cmd, bundle))
    check(history["verified_inputs"] == 0 and history["portable"]["verified_inputs"] == 1 and
          history == json.loads(execute(cmd, bundle)), "portable evidence counted twice")
    changed = json.loads(bundle)
    changed["evidence"]["expires"] += 1
    invalid = subprocess.run(cmd, input=json.dumps(changed), text=True, capture_output=True, timeout=15)
    check(invalid.returncode != 0 and "Error:" in invalid.stderr, "tampered review accepted")
    cfg["peers"]["reviewer"]["reviews"] = False
    configure()
    revoked = json.loads(execute(command(container, CLI, "reputation", dest, "analyst")))
    check(revoked["portable"]["ignored"] == 1 and not revoked["portable"]["verified_inputs"],
          "review persisted after reviewer removal")
    return {"verifiedInLinux": history, "duplicateIgnored": True, "modificationDenied": True,
            "removedReviewerEnforced": True}


async def network(home, trace, on_device, hardware):
    root = "/lab/" + secrets.token_hex(12)
    with site() as container, isolated_forwarder() as sock:
        async with child(command(container, "python3", "mesh_site.py", root), '{"op":"stop"}') as guest:
            remote = (await asyncio.wait_for(receive(guest), 10))["socket"]
            ids = setup_profiles(home, root, sock, remote, container, hardware)
            async with child(command(container, "python3", "-c", START), "stop") as worker:
                check(await asyncio.wait_for(worker.stdout.readline(), 10) == b"ready\n", "worker startup")
                await send(guest, '{"op":"route"}')
                check((await receive(guest))["ready"], "route missing")
                async with link(sock, root, guest, endpoint(container)) as session:
                    report = await online(home, trace, ids, container, on_device)
                    report["referrals"] = await referrals(home, root, sock, trace)
                if hardware:
                    report["proof"]["device"] = json.loads(execute([CLI, "device-pin", home]))
                report["portable"] = await asyncio.to_thread(portable_review, home, container, report)
                report["traffic"] = session["host"]
                return report


async def integrated_recall(home, trace, note, on_device):
    # Every process, fixture, model and network used here is local. The private note is synthetic.
    from frameworks.ndn_memory import NdnRetriever
    from runtime_trial import verify as verify_runtime
    from model_assets import MODEL
    from routing import grounded_answer
    task = "Where can I get new car tires?"
    check(not ndn_core.Agent(home).prepare(task)["evidence"], "expected a keyword miss")
    execute([CLI, "semantic", home, MODEL])
    async with client(home, trace) as c:
        context = await c.call("ndn_prepare", query=task)
    check(context["evidence"] == [note], "semantic recall after publisher shutdown failed")
    check(not await NdnRetriever(profile=home).ainvoke(task), "private text reached default adapter")
    await verify_runtime(home, task, note, private=True)
    docs = await NdnRetriever(profile=home, include_private_imports=True).ainvoke(task)
    check(len(docs) == 1 and docs[0].metadata["packet_sha256"] == note["packet_sha256"],
          "Python retriever did not preserve provenance")
    execute(["node", "frameworks/check.mjs", home, task, note["uri"], note["packet_sha256"], "private"],
            timeout=60)
    answer = grounded_answer(task, context) if on_device else None
    if answer and answer["source"]:
        check(answer["source"]["packet_sha256"] == note["packet_sha256"], "wrong model citation")
    return {"question": task, "keywordMatch": False, "retrieval": context["mode"],
            "privateImportsExcludedByDefault": True, "author": note["author"], "uri": note["uri"],
            "frameworks": ["Pydantic AI", "LangChain create_agent", "LangChain Python", "LangChain JavaScript", "AI SDK with mock provider"],
            "onDevice": answer}


async def main(on_device, integrations=False, hardware=False):
    with tempfile.TemporaryDirectory() as directory:
        home = Path(directory) / "reviewer"
        trace = []
        report = await network(home, trace, on_device, hardware)
        # Both forwarders, the first MCP process and the entire publisher are gone.
        hit = report["memory"]
        local = ndn_core.Agent(home)
        private = local.prepare("Vehicle service")["evidence"][0]
        check(private["id"] == report["privateImport"], "offline private import")
        check(local_node(home, "prepare", "Vehicle service")["evidence"] == [private], "Node private import")
        check(local.reputation("analyst") == local_node(home, "reputation", "analyst") == report["reputation"],
              "offline work history")
        check(local.context(TOPIC)["memories"][0] == hit, "Python offline recall")
        check(local_node(home, "context", TOPIC)["memories"][0] == hit, "Node offline recall")
        async with client(home, trace) as c:
            check((await c.call("ndn_recall", query=TOPIC))["memories"][0] == hit, "MCP restart recall")
            resources = (await c.request("resources/list"))["result"]["resources"]
            check(hit["uri"] in [r["uri"] for r in resources], "missing MCP resource")
            content = (await c.request("resources/read", uri=hit["uri"]))["result"]["contents"][0]
            check(json.loads(content["text"]) == hit, "wrong offline citation")
        report["livePeerAuthentication"] = "ML-DSA-87"
        report["offline"] = ["Python", "Node", "new MCP process"]
        if integrations:
            report["privateRecall"] = await integrated_recall(home, trace, private, on_device)
        config = json.loads((home / "agent.json").read_text())
        report["independentVerification"] = verify(report, config["root"], config["public_key"],
                                                    config["peers"]["analyst"]["public_key"])
        config.update(peers={}, socket=None)
        (home / "agent.json").write_text(json.dumps(config))
        check(not local.prepare("Vehicle service")["evidence"], "removed private sender remained trusted")
        check(not local.recall(TOPIC)["memories"], "removed publisher remained trusted")
        async with client(home, trace) as c:
            available = (await c.request("tools/list"))["result"]["tools"]
            check(sorted(t["name"] for t in available) == ["ndn_prepare", "ndn_recall", "ndn_remember"], "offline tool scope")
        report["trustRemovalEnforced"] = True
        report["mcp"] = {"messages": trace}
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--on-device", action="store_true")
    parser.add_argument("--integrations", action="store_true", help="Requires ./setup-frameworks.sh")
    parser.add_argument("--hardware", action="store_true", help="Require a Mac Secure Enclave co-signature")
    args = parser.parse_args()
    if args.integrations:
        import os
        for flag in ("LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING"):
            os.environ[flag] = "false"
    print(json.dumps(asyncio.run(main(args.on_device, args.integrations, args.hardware)), indent=2))
