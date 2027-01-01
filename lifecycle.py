"""Publish, crash, restore and verify delivery across the Mac and a Linux container."""
import argparse
import asyncio
from contextlib import AsyncExitStack, suppress
import json
from pathlib import Path
import secrets
import tempfile
import time

import ndn_core
from container_lab import command, endpoint, site
from forwarder import ROOT, isolated_forwarder, control
from ndn.encoding import Name
from machines import faces, route
from mesh import Agent, child, link, send, receive
from watch import reader
from live import prepare_model
from verify_field import verify

INITIAL = ("reviewer", "analyst")
SPAN = 8


class Run:
    def __init__(self, sock, remote, container, store, root):
        self.sock, self.remote, self.container = sock, remote, container
        self.root = root
        self.boot = int(time.time())
        self.issuer = secrets.token_bytes(32)
        self.anchor = ndn_core.public_key(self.issuer).hex()
        self.store = Path(store)
        self.secrets = {}
        self.peers = {}
        self.routes = {}
        self.revision = 0
        self.proof = {"authority": self.anchor, "boot": self.boot, "span": SPAN, "controls": []}

    async def launch(self, role, members=INITIAL):
        linux = role == "analyst"
        argv = [".build/bin/ndn-peer", self.remote if linux else self.sock, self.root,
                ",".join(members), role, str(self.boot), str(SPAN), "165", self.anchor]
        if linux:
            argv = command(self.container, *argv)
        else:
            before = faces(self.sock)
            argv.append(str(self.store / role))
        proc = await asyncio.create_subprocess_exec(*argv, cwd=ROOT,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
        peer = Agent(role, proc, self.root, self.issuer)
        self.peers[role] = peer
        if not linux:
            # A recovered peer may announce immediately after replay. Register its
            # still-idle face while it waits for the recovery secret.
            async with asyncio.timeout(5):
                while not (faces(self.sock, idle=True) - before):
                    await asyncio.sleep(0.02)
            self.routes[role] = route(self.sock, before, self.root + "/" + role)
            proc.stdin.write(self.secrets.setdefault(role, secrets.token_bytes(32)))
            await proc.stdin.drain()
        ready = await peer.result()
        if not ready["ready"]:
            raise RuntimeError("failed to enroll")
        if "generation" in ready:
            peer.generations = ready["generation"]
        return ready

    async def stop(self, role, *, crash=False):
        peer = self.peers.pop(role)
        await peer.close()
        proc = peer.proc
        if proc.returncode is None:
            if crash:
                proc.kill()
            else:
                with suppress(BrokenPipeError, ConnectionResetError):
                    await send(proc, "stop")
            proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), 5)
            except TimeoutError:
                proc.kill()
                await proc.wait()
                raise
        if proc.returncode != (-9 if crash else 0):
            raise RuntimeError(f"{role} exited with {proc.returncode}")

    async def close(self):
        await asyncio.gather(*(self.stop(r) for r in list(self.peers)))

    async def tell(self, role, cmd):
        await send(self.peers[role].proc, cmd)

    async def broadcast(self, cmd):
        await asyncio.gather(*(self.tell(r, cmd) for r in self.peers))

    async def snapshot(self):
        await self.broadcast("status")
        rows = await asyncio.gather(*(p.result() for p in self.peers.values()))
        return {role: row["status"] for role, row in zip(self.peers, rows, strict=True)}

    async def wait(self, check, seconds=15):
        deadline = time.monotonic() + seconds
        while True:
            rows = await self.snapshot()
            if check(rows):
                return rows
            if time.monotonic() >= deadline:
                raise TimeoutError(f"replicas failed to converge {rows}")
            await asyncio.sleep(0.06)

    def signed(self, action, generation=0):
        number = self.revision + 1
        event = {"boot": self.boot, "revision": number, "action": action,
                 "role": "observer", "generation": generation}
        return ndn_core.sign_data(Name.to_bytes(f"{self.root}/control/{number}"),
            Name.to_bytes(self.root + "/KEY/authority"), json.dumps(event).encode(), self.issuer, 60000)

    async def change(self, wire, *, accept=True):
        await self.broadcast("control " + wire.hex())
        rows = await asyncio.gather(*(p.result() for p in self.peers.values()))
        if accept:
            self.revision += 1
            self.proof["controls"].append(wire.hex())
        if any(r != {"accepted": accept, "policy": self.revision} for r in rows):
            raise RuntimeError(f"control disagreement {rows}")

    def view(self):
        return json.loads((self.store / "reviewer/view.json").read_text())

    async def settle(self):
        await self.broadcast("pause")
        group = await self.wait(lambda g: all(g[r] == g["reviewer"] for r in g))
        return group["reviewer"]

    async def join(self):
        await self.launch("observer")
        await self.tell("observer", "start")
        await asyncio.sleep(0.36)
        if any("observer" in row for row in (await self.snapshot()).values()):
            raise RuntimeError("candidate active before admission")
        admission = self.signed("join")
        await self.change(admission[:-1] + bytes([admission[-1] ^ 1]), accept=False)
        await self.change(admission)
        await self.change(admission, accept=False)
        await self.broadcast("start")
        await self.wait(lambda g: all(row["observer"]["delivered"] >= 3 for row in g.values()))
        joined = await self.settle()
        self.observer_key = (joined["observer"]["delivered"] - 1) // SPAN + 1
        if self.peers["observer"].generations != self.observer_key:
            raise RuntimeError("observer key and delivered sequence disagree")
        return joined

    async def offline(self):
        await self.stop("observer")
        control(self.sock, "route-add", "prefix=" + self.root + "/observer", self.routes["reviewer"])

    async def revoke(self):
        wire = self.signed("revoke", self.observer_key)
        await self.change(wire)
        await self.change(wire, accept=False)
        if self.view()["revoked"] != [["observer", self.observer_key]]:
            raise RuntimeError("rejected or incomplete revocation")
        return wire

    async def leave(self, revoked, joined):
        await self.change(self.signed("leave"))
        await self.change(self.signed("join"), accept=False)
        await self.stop("reviewer", crash=True)
        ready = await self.launch("reviewer")
        await self.change(revoked, accept=False)
        view = self.view()
        if (view["revision"] != 3 or "observer" in view["members"] or
                view["revoked"] != [["observer", self.observer_key]] or "observer" in view["heads"]):
            raise RuntimeError("lost membership or revocation on restart")
        await self.broadcast("start")
        await self.wait(lambda g: all(row[r]["delivered"] >= joined[r]["delivered"] + 2
                                      for row in g.values() for r in INITIAL))
        final = await self.settle()
        if set(final) != set(INITIAL):
            raise RuntimeError("removed peer remained in the vector")
        return {"joined": joined, "removed": "observer", "survivors": final,
                "revision": view["revision"], "revoked": view["revoked"],
                "replayedAfterRemoval": ready["replayed"], "alteredControlRejected": True,
                "staleControlRejected": True, "retiredIdentityRejected": True}

    async def restart(self):
        await self.broadcast("start")
        before = await self.wait(lambda group: all(
            e["delivered"] >= 4 for row in group.values() for e in row.values()))
        checkpoint = before["reviewer"]
        await self.stop("reviewer", crash=True)
        cutoff = checkpoint["analyst"]["delivered"]
        advanced = await self.wait(lambda group: group["analyst"]["analyst"]["delivered"] >= cutoff + 5)
        target = advanced["analyst"]["analyst"]["delivered"]
        restored = await self.launch("reviewer")
        if not restored.get("replayed"):
            raise RuntimeError("recovery skipped the journal")
        await self.tell("reviewer", "start")
        await self.wait(lambda g: g["reviewer"]["analyst"]["delivered"] >= target and
                        g["analyst"]["reviewer"]["delivered"] >= checkpoint["reviewer"]["delivered"] + 3)
        await self.broadcast("pause")
        end = await self.wait(lambda g: g["reviewer"] == g["analyst"])
        return {"signal": "SIGKILL", "restoredEvents": restored["replayed"],
                "committedBeforeCrash": checkpoint, "linuxAtRestart": target,
                "converged": end["reviewer"]}


async def main(on_device):
    prepare_model("on-device" if on_device else "rules")
    with site() as container, isolated_forwarder() as sock, tempfile.TemporaryDirectory() as store:
        async with AsyncExitStack() as stack:
            guest = await stack.enter_async_context(child(
                command(container, "python3", "mesh_site.py", root := "/lab/" + secrets.token_hex(12)),
                '{"op":"stop"}'))
            remote = (await asyncio.wait_for(receive(guest), 10))["socket"]
            run = Run(sock, remote, container, store, root)
            stack.push_async_callback(run.close)
            for role in INITIAL:
                await run.launch(role)
            await send(guest, '{"op":"route"}')
            if not (await asyncio.wait_for(receive(guest), 8))["ready"]:
                raise RuntimeError("missing container routes")
            async with link(sock, root, guest, endpoint(container)):
                restart = await run.restart()
                joined = await run.join()
                async with reader(run, SPAN) as client:
                    revoked, evidence = await client.trial(on_device)
                    membership = await run.leave(revoked, joined)
                    await client.denied(10)
                    evidence["deniedAfterRestart"] = True
                    evidence["messages"] = client.trace
                    report = {"namespace": root, "restart": restart, "membership": membership,
                              "mcp": evidence, "proof": run.proof}
                    verify(report, run.anchor)
                    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--on-device", action="store_true", help="Use a local Mac model on the offline reading")
    print(json.dumps(asyncio.run(main(parser.parse_args().on_device)), indent=2))
