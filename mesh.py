"""Exercise continuous three-publisher SVS through complete link outages."""
import argparse
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager, suppress
import hashlib
import json
from pathlib import Path
import secrets
import ssl
import tempfile
import time

import ndn_core

from container_lab import command, endpoint, site
from forwarder import ROOT, isolated_forwarder
from machines import faces, identity, relay, route
from verify_mesh import capture

ROLES = ("reviewer", "observer", "analyst")
REMOTE = "analyst"


async def send(proc, text):
    proc.stdin.write((text + "\n").encode())
    await proc.stdin.drain()


async def receive(proc):
    line = await proc.stdout.readline()
    if not line:
        raise RuntimeError(f"child {proc.pid} closed its control channel")
    return json.loads(line)


@asynccontextmanager
async def child(argv, stop):
    proc = await asyncio.create_subprocess_exec(*argv, cwd=ROOT,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    try:
        yield proc
    finally:
        if proc.returncode is None:
            with suppress(BrokenPipeError, ConnectionResetError, TimeoutError):
                await send(proc, stop)
                proc.stdin.close()
                await asyncio.wait_for(proc.wait(), 4)
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if proc.returncode:
        raise RuntimeError(f"{argv[0]} exited with {proc.returncode}")


class Agent:
    """Local enrollment and test telemetry. No peer publication is sent over this pipe."""
    def __init__(self, role, proc, root, issuer):
        self.role, self.proc, self.root, self.issuer = role, proc, root, issuer
        self.records = asyncio.Queue()
        self.generations = 0
        self.last_pin = None
        self.last_certificate = None
        self.reader = asyncio.create_task(self.read())

    async def read(self):
        try:
            while True:
                row = await receive(self.proc)
                if "enroll" in row:
                    pin = bytes.fromhex(row["pin"])
                    if row["enroll"] != self.generations + 1 or pin == self.last_pin:
                        raise ValueError("unexpected enrollment generation or key")
                    self.generations += 1
                    self.last_pin = pin
                    cert = ndn_core.issue_certificate(self.root, self.role, self.generations,
                                                      pin, self.issuer, int(time.time()))
                    self.last_certificate = cert
                    await send(self.proc, f"cert {self.generations} {cert.hex()}")
                else:
                    self.records.put_nowait(row)
        except Exception as exc:
            self.records.put_nowait(exc)

    async def result(self):
        record = await asyncio.wait_for(self.records.get(), 8)
        if isinstance(record, Exception):
            raise record
        return record

    async def close(self):
        self.reader.cancel()
        await asyncio.gather(self.reader, return_exceptions=True)


@asynccontextmanager
async def link(sock, root, guest, address):
    with tempfile.TemporaryDirectory() as directory:
        ctx, cert = identity(directory, "host")
        await send(guest, json.dumps({"op": "connect", "cert": cert}))
        remote = (await asyncio.wait_for(receive(guest), 8))["cert"]
        ctx.load_verify_locations(cadata=remote)
        channel = await asyncio.wait_for(asyncio.open_connection(
            *address, ssl=ctx, server_hostname="guest.ndn.invalid"), 10)
        remote_fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(remote)).hexdigest()
        async with relay(sock, channel, root + "/" + REMOTE) as counts:
            if not (await asyncio.wait_for(receive(guest), 8))["ready"]:
                raise RuntimeError("guest routes unavailable")
            session = {"guestTlsSha256": remote_fingerprint, "host": counts}
            yield session
            counts.quiesce()
            await send(guest, '{"op":"cut"}')
            session["guest"] = await asyncio.wait_for(receive(guest), 8)
        if any(n <= 0 for side in ("host", "guest") for n in session[side].values()):
            raise ValueError("expected traffic in both directions")


async def broadcast(agents, text):
    await asyncio.gather(*(send(agent.proc, text) for agent in agents))


async def status(agents):
    await broadcast(agents, "status")
    rows = await asyncio.gather(*(agent.result() for agent in agents))
    return dict(zip(ROLES, rows, strict=True))


def counts(records):
    return {r: {p: records[r]["status"][p]["delivered"] for p in ROLES} for r in ROLES}


def converged(records):
    for role in ROLES:
        row = records[role]
        if row["pending"] or row["status"] != records[ROLES[0]]["status"]:
            return False
        if any(v["advertised"] != v["delivered"] for v in row["status"].values()):
            return False
    return True


async def until(agents, condition, label, seconds=20):
    end = time.monotonic() + seconds
    while True:
        rows = await status(agents)
        if condition(rows):
            return rows
        if time.monotonic() >= end:
            raise TimeoutError(f"{label} failed: {json.dumps(rows)}")
        await asyncio.sleep(0.06)


def crossed(a, b):
    return (a == REMOTE) != (b == REMOTE)


def check_cut(before, partition):
    drained = 0
    for role in ROLES:
        for publisher in ROLES:
            item = partition[role]["status"][publisher]
            previous = before[role][publisher]
            delivered = item["delivered"]
            if not previous <= delivered <= item["advertised"]:
                raise RuntimeError("invalid delivery progression")
            if crossed(role, publisher):
                if item["advertised"] > before[publisher][publisher]:
                    raise RuntimeError(f"{role} learned new {publisher} progress while disconnected")
                drained += delivered - previous
            elif delivered <= previous:
                raise RuntimeError("healthy site failed to make progress")
    return drained


async def exercise(agents, sock, root, guest, address, args):
    sessions, cuts = [], []
    minimum = {name: 2 for name in ROLES}
    for index in range(args.cycles + 1):
        async with link(sock, root, guest, address) as session:
            sessions.append(session)
            if index == 0:
                await broadcast(agents, "start")
            began = time.monotonic()
            rows = await until(agents, lambda rows: all(
                row["status"][p]["delivered"] >= target
                for row in rows.values() for p, target in minimum.items()), "online recovery")
            if index:
                cuts[-1]["catchUpMs"] = round((time.monotonic() - began) * 1000)
                cuts[-1]["recoveredWhilePublishing"] = counts(rows)
            if index < args.cycles:
                await broadcast(agents, "prepare")
                await until(agents, lambda rows: all(row["standby"] >= 7 for row in rows.values()),
                            "pre-enrollment")
                enrollment = [agent.generations for agent in agents]
            if index == args.cycles:
                if args.follow:
                    while True:
                        await asyncio.sleep(5)
                        print(json.dumps(counts(await status(agents))), flush=True)
                await broadcast(agents, "pause")
                final = await until(agents, converged, "matching publication digests")
                break

        # Both relay sockets are gone. A delayed read may still complete
        # from a site's own content store. Bound it by the source high-water
        # mark at disconnection, independently of the reader's position.
        start = time.monotonic()
        before = counts(await status(agents))
        partition = await until(agents, lambda rows: all(
            rows[p]["status"][p]["delivered"] >= before[p][p] + args.span + 2 for p in ROLES),
            "independent production", max(20, (args.span + 3) * args.period_ms / 500))
        after = counts(partition)
        drained = check_cut(before, partition)
        if enrollment != [agent.generations for agent in agents]:
            raise RuntimeError("unexpected issuer dependency during outage")
        if args.loss:
            await send(agents[ROLES.index(REMOTE)].proc, "drop-next")
        cuts.append({"enrollmentsDuringCut": 0, "earlierPacketsDelivered": drained, "offlineMs": round((time.monotonic() - start) * 1000),
                     "disconnected": before, "beforeReconnect": after})
        minimum = {p: after[p][p] + 2 for p in ROLES}

    if len(set(s["guestTlsSha256"] for s in sessions)) != len(sessions):
        raise RuntimeError("link certificate was reused")
    if args.loss and (final[REMOTE]["dropped"] != args.cycles or final[REMOTE]["retries"] < args.cycles):
        raise RuntimeError("missing retransmission evidence")
    results = final[ROLES[0]]["status"]
    for member in ROLES:
        row = results[member]
        if row["certificates"] != (row["delivered"] - 1) // args.span + 1:
            raise RuntimeError("incomplete certificate history")
    return {"namespace": root, "deployment": "macOS and Linux container",
            "publishers": list(ROLES), "containerPublisher": REMOTE, "keySpan": args.span,
            "periodMs": args.period_ms, "links": sessions, "partitions": cuts,
            "verifiedPerReplica": sum(row["delivered"] for row in results.values()),
            "replicas": final}


async def run(args):
    with site() as container, isolated_forwarder() as sock:
        root = "/lab/" + secrets.token_hex(12)
        issuer = secrets.token_bytes(32)
        anchor = ndn_core.public_key(issuer).hex()
        boot = str(int(time.time()))
        address = endpoint(container)
        async with AsyncExitStack() as stack:
            guest = await stack.enter_async_context(child(
                command(container, "python3", "mesh_site.py", root), '{"op":"stop"}'))
            remote_sock = (await asyncio.wait_for(receive(guest), 10))["socket"]
            agents = []
            for role in ROLES:
                remote = role == REMOTE
                argv = [".build/bin/ndn-peer", remote_sock if remote else sock, root, ",".join(ROLES),
                        role, boot, str(args.span), str(args.period_ms), anchor]
                if remote:
                    argv = command(container, *argv)
                else:
                    before = faces(sock)
                proc = await stack.enter_async_context(child(argv, "stop"))
                agent = Agent(role, proc, root, issuer)
                stack.push_async_callback(agent.close)
                if not (await agent.result())["ready"]:
                    raise RuntimeError("publisher did not enroll")
                if remote:
                    await send(guest, '{"op":"route"}')
                    if not (await asyncio.wait_for(receive(guest), 8))["ready"]:
                        raise RuntimeError("missing route")
                else:
                    route(sock, before, root + "/" + role)
                agents.append(agent)
            report = await exercise(agents, sock, root, guest, address, args)
            report.update(boot=int(boot), authority=anchor, verifiedAt=int(time.time()))
            journal = Path(sock).parent / "journal-0"
            report["independentCheck"] = await asyncio.to_thread(capture, report, journal, args.save)
            return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cycles", type=int, default=2, help="number of complete link outages")
    parser.add_argument("--span", type=int, default=4, help="publications per signing key")
    parser.add_argument("--period-ms", type=int, default=220)
    parser.add_argument("--save", type=Path, help="Save all used certificates and signed publications")
    parser.add_argument("--loss", action="store_true", help="discard one publication per reconnect in Linux")
    parser.add_argument("--follow", action="store_true", help="keep publishing after recovery until Ctrl-C")
    args = parser.parse_args()
    if args.save and (args.save.exists() or args.follow):
        parser.error("use --save with a new file and a finite run")
    if args.cycles < 0 or not 2 <= args.span <= 64 or not 50 <= args.period_ms <= 2000:
        parser.error("require nonnegative cycles, span 2..64 and period 50..2000 ms")
    try:
        print(json.dumps(asyncio.run(run(args)), indent=2))
    except KeyboardInterrupt:
        pass
