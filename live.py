"""Start two independent agents on one private NDNd, then audit through MCP."""
import argparse
import asyncio
import json
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time

import ndn_core

from forwarder import ROOT, control, isolated_forwarder


async def run_agents(sock, root, mode, *, analyst_command=None, analyst_sock=None):
    processes = []

    async def start(command, endpoint=sock):
        proc = await asyncio.create_subprocess_exec(
            *command, endpoint, root, mode, cwd=ROOT, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
        )
        processes.append(proc)
        return proc

    async def read(proc):
        line = await proc.stdout.readline()
        if not line:
            raise RuntimeError(f"agent {proc.pid} exited early with {await proc.wait()}")
        return json.loads(line)

    try:
        control(sock, "strategy-set", "prefix=" + root + "/samples",
                "strategy=/localhost/nfd/strategy/multicast/v=1")
        async with asyncio.timeout(75 if mode == "on-device" else 22):
            reviewer = await start([sys.executable, "reviewer.py"])
            analyst = await start(analyst_command or ["node", "analyst.mjs"], analyst_sock or sock)
            reviewer_ready, analyst_ready = await asyncio.gather(read(reviewer), read(analyst))
            # Each producer receives only its own signed role grant and the
            # public trust anchor. Peers discover each other over NDN.
            authority = secrets.token_bytes(32)
            anchor = ndn_core.public_key(authority)
            now = int(time.time())
            prefixes = {}
            for proc, role, ready in [(analyst, "analyst", analyst_ready),
                                      (reviewer, "reviewer", reviewer_ready)]:
                pin = bytes.fromhex(ready["pin"])
                grant = ndn_core.issue(root, role, pin, authority, now)
                prefixes[role] = json.loads(ndn_core.authorize(
                    grant, root, role, "sync", anchor, now))["prefix"]
                config = {"anchor": anchor.hex(), "grant": grant.hex()}
                proc.stdin.write(json.dumps(config).encode() + b"\n")
                await proc.stdin.drain()
            if not all(r.get("serving") for r in await asyncio.gather(read(reviewer), read(analyst))):
                raise RuntimeError("provisioning incomplete")
            for proc in processes:
                proc.stdin.write(b"start\n")
                await proc.stdin.drain()
            review, analysis = await asyncio.gather(read(reviewer), read(analyst))
            if (review["verifiedReport"] != analysis["report"] or
                    analysis["verifiedDecision"] != review["decision"] or
                    review["verifiedReceipt"] != analysis["receipt"]):
                raise ValueError("agents disagree on packet hashes")
            # Lifecycle barrier only. Both producers keep serving until the
            # receiver confirms the final signed packet over NDN.
            for proc in processes:
                proc.stdin.write(b"stop\n")
                await proc.stdin.drain()
                proc.stdin.close()
            if any(await asyncio.gather(*(p.wait() for p in processes))):
                raise RuntimeError("agent failed after exchange")
            if review["discovered"] != prefixes["analyst"] or analysis["discovered"] != prefixes["reviewer"]:
                raise ValueError("discovery resolved unexpected peer")
            return review, analysis, reviewer_ready["pin"], analyst_ready["pin"]
    finally:
        for proc in processes:
            if proc.returncode is None:
                proc.kill()
            await proc.wait()


AUDIT = ROOT.parent / "ndn-mcp-rs/target/debug/ndn-audit"
REPO = ROOT.parent / "ndn-repo-rs/target/debug/ndn-repo"


def write_policy(sock, objects):
    path = Path(sock).with_name("policy.json")
    path.write_text(json.dumps({"socket": sock, "objects": objects}, indent=2))
    return path


def audit(policy, trace):
    command = [AUDIT, policy] + (["--trace"] if trace is not None else [])
    return json.loads(subprocess.check_output(command, stderr=trace, timeout=15))


def capture(directory, policy, objects):
    subprocess.run([REPO, "capture", policy, directory], check=True, timeout=10)
    # Offline check uses only the catalog. A replay always replaces this inert path.
    catalog = {"socket": "/unused/ndnd.sock", "objects": objects}
    with (directory / "catalog.json").open("x") as out:
        json.dump(catalog, out, indent=2)
        out.write("\n")


async def restore(directory, trace=None):
    objects = json.loads((directory / "catalog.json").read_text())["objects"]
    with isolated_forwarder() as sock:
        policy = write_policy(sock, objects)
        repo = await asyncio.create_subprocess_exec(
            REPO, "serve", policy, directory, stdout=asyncio.subprocess.PIPE)
        try:
            if await asyncio.wait_for(repo.stdout.readline(), 5) != b"ready\n":
                raise RuntimeError("repository failed to verify the snapshot")
            # Only the repository and this read-only control query have connected
            # to the new private instance. The query face already sent an Interest.
            faces = [line.split()[0] for line in control(sock, "face-list").splitlines()
                     if "remote=fd://" in line and "in={0i 0d 0n 0B}" in line]
            if len(faces) != 1:
                raise RuntimeError("cannot identify a unique repository face")
            face_id = faces[0].split("=")[1]
            for obj in objects:
                control(sock, "route-add", "prefix=" + obj["name"], "face=" + face_id)
            result = await asyncio.to_thread(audit, policy, trace)
            for _ in objects:
                if await asyncio.wait_for(repo.stdout.readline(), 2) != b"served\n":
                    raise RuntimeError("missing repository delivery")
            return {"newForwarder": True, "repositoryReplies": len(objects), "mcp": result}
        finally:
            if repo.returncode is None:
                repo.terminate()
            await repo.wait()


def prepare_model(mode):
    if mode == "on-device":
        model = ROOT / ".build/bin/local-choice"
        source = ROOT / "LocalChoice.swift"
        if not model.exists() or model.stat().st_mtime < source.stat().st_mtime:
            subprocess.run(["swiftc", "-parse-as-library", source, "-o", model], check=True, timeout=90)


def cache_hits(sock):
    stats = dict(row.strip().split("=") for row in control(sock, "cs-info").splitlines() if "=" in row)
    return int(stats["nHits"])


async def run(mode="rules", trace=None, save=None, *, exchange=None):
    prepare_model(mode)
    root = "/lab/" + secrets.token_hex(12)
    with tempfile.TemporaryDirectory() as tmp:
        directory = save or Path(tmp, "snapshot")
        if directory.exists():
            raise FileExistsError(f"Use a new snapshot directory. {directory} already exists")
        with isolated_forwarder() as sock:
            if exchange is None:
                review, analysis, reviewer, analyst = await run_agents(sock, root, mode)
                record = {"python": review, "javascript": analysis}
            else:
                # Wait until the inter-forwarder link and remote guest process
                # have shut down. The following reads must hit the local cache.
                record, reviewer, analyst = await exchange(sock, root, mode)
                review, analysis = record["reviewer"], record["analyst"]
            objects = [
                {"id": "report", "name": review["discovered"] + "/report", "key_name": review["discovered"] + "/KEY/run",
                 "public_key": analyst, "packet_sha256": analysis["report"]},
                {"id": "decision", "name": analysis["discovered"] + "/decision", "key_name": analysis["discovered"] + "/KEY/run",
                 "public_key": reviewer, "packet_sha256": review["decision"]},
            ]
            policy = write_policy(sock, objects)
            before = cache_hits(sock)
            result = audit(policy, trace)
            hits = cache_hits(sock) - before
            if hits < len(objects):
                raise ValueError("cache recovery was not observed")
            capture(directory, policy, objects)
        # Agents, the capture process and the first NDNd are all gone at this point.
        recovery = await restore(directory, trace)
        if recovery.pop("mcp") != result:
            raise ValueError("restored evidence differs from cache")
        return {"namespace": root, "mode": mode, **record,
                "mcp": result, "ndndCacheHits": hits, "coldRecovery": recovery}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--on-device", action="store_true", help="Use Apple Foundation Models for both choices")
    paths = parser.add_mutually_exclusive_group()
    paths.add_argument("--save", type=Path, help="Keep a verified snapshot in a new directory")
    paths.add_argument("--restore", type=Path, help="Replay an existing trusted snapshot without agents")
    args = parser.parse_args()
    if args.restore and args.on_device:
        parser.error("--restore runs without agents")
    operation = restore(args.restore) if args.restore else run(
        "on-device" if args.on_device else "rules", save=args.save)
    print(json.dumps(asyncio.run(operation), indent=2))
