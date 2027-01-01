"""Exercise a live Rust MCP server while publishers change and disconnect."""
import asyncio
from contextlib import asynccontextmanager
import json
import time

from forwarder import ROOT
from mesh import receive, send
from live import cache_hits
from reviewer import choose, assess
from transport import fetch, run_connected
from verify_mesh import check

META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientCapabilities": {},
        "io.modelcontextprotocol/clientInfo": {"name": "field-reader", "version": "1.0"}}
ID = "io.modelcontextprotocol/subscriptionId"
ACK = "notifications/subscriptions/acknowledged"
UPDATE = "notifications/resources/updated"


class Reader:
    def __init__(self, run, proc):
        self.run, self.proc = run, proc
        self.trace = []

    def uri(self, role):
        return f"ndn:{self.run.root}/{role}/latest"

    async def request(self, number, method, **params):
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        if number is not None:
            message["id"] = number
            params["_meta"] = META
        self.trace.append(message)
        await send(self.proc, json.dumps(message))

    async def next(self):
        row = await asyncio.wait_for(receive(self.proc), 7)
        self.trace.append(row)
        return row

    async def result(self, number):
        row = await self.next()
        check(row.get("id") == number and "result" in row, f"unexpected response {row}")
        return row["result"]

    async def listen(self, number, role):
        uri = self.uri(role)
        await self.request(number, "subscriptions/listen",
                           notifications={"resourceSubscriptions": [uri, self.uri("reviewer")]})
        ack = await self.next()
        check(ack.get("method") == ACK and ack["params"]["_meta"][ID] == number, f"missing ack {ack}")
        check(ack["params"]["notifications"] == {"resourceSubscriptions": [uri]}, "incorrect filter")
        await self.updated(number, role)

    async def updated(self, number, role):
        event = await self.next()
        check(event.get("method") == UPDATE and event["params"]["_meta"][ID] == number
              and event["params"]["uri"] == self.uri(role)
              and set(event["params"]) == {"uri", "_meta"}, f"unexpected notification {event}")

    async def read(self, number, role):
        await self.request(number, "resources/read", uri=self.uri(role))
        result = await self.result(number)
        record = json.loads(result["contents"][0]["text"])
        sample = json.loads(record["untrusted_text"])
        check(sample["publisher"] == role and sample["simulated"], "unexpected sample")
        check(record["packet_sha256"] == self.run.view()["heads"][role]["digest"], "stale data")
        return record

    async def denied(self, number):
        await self.request(number, "resources/read", uri=self.uri("observer"))
        row = await self.next()
        check(row.get("id") == number and "error" in row and "result" not in row,
              f"unexpected read after revocation {row}")

    async def trial(self, on_device):
        await self.request(1, "server/discover")
        info = await self.result(1)
        check(info["capabilities"]["resources"]["subscribe"], "missing resource support")
        await self.listen(2, "analyst")
        first = await self.read(3, "analyst")
        before = json.loads(first["untrusted_text"])["sequence"]
        await self.run.tell("analyst", "start")
        await self.updated(2, "analyst")
        await self.run.tell("analyst", "pause")
        await self.run.settle()
        await self.request(None, "notifications/cancelled", requestId=2)
        await self.request(4, "resources/read", uri=self.uri("analyst"))
        # A final update may have been queued before cancellation.
        while True:
            row = await self.next()
            if row.get("id") == 4:
                break
            check(row.get("method") == UPDATE and row["params"]["_meta"][ID] == 2
                  and row["params"]["uri"] == self.uri("analyst"), f"unexpected message {row}")
        latest = json.loads(row["result"]["contents"][0]["text"])
        after = json.loads(latest["untrusted_text"])["sequence"]
        check(after > before, "notification did not follow new data")
        await self.listen(5, "observer")
        original = await self.read(6, "observer")
        pin = self.run.peers["observer"].last_pin
        self.run.proof["certificate"] = self.run.peers["observer"].last_certificate.hex()
        await self.run.offline()
        await self.run.tell("analyst", "start")
        await self.run.wait(lambda g: g["reviewer"]["analyst"]["delivered"] >= after + 2)
        await self.run.settle()
        hits = cache_hits(self.run.sock)
        offline = await self.read(7, "observer")
        self.run.proof["readAt"] = int(time.time())
        cache_delta = cache_hits(self.run.sock) - hits
        check(offline == original and cache_delta >= 2, "offline certificate or Data cache miss")
        samples = json.loads(offline["untrusted_text"])["latencyMs"]
        check(isinstance(samples, list) and len(samples) == 3 and
              all(type(n) is int and 0 <= n <= 60000 for n in samples), "invalid measurements")
        proposal = "repeatMeasurement"
        advice = await choose(samples, proposal) if on_device else proposal
        review = {"engine": "Apple Foundation Models" if on_device else "rule",
                  "latencyMs": samples, "proposal": proposal, "advice": advice,
                  "followUp": assess(samples, advice), "sourceSha256": offline["packet_sha256"],
                  "executed": False}
        revoked = await self.run.revoke()
        end = await self.result(5)
        check(end["resultType"] == "complete" and end["_meta"][ID] == 5, "stream teardown")
        await self.denied(8)
        # A raw consumer with the old public key can still read the cached
        # bytes. The MCP decision must be based on policy, not a cache miss.
        hits = cache_hits(self.run.sock)
        packet = await run_connected(self.run.sock, lambda app: fetch(
            app, original["name"], original["key_name"], pin))
        check(packet.packet_sha256 == original["packet_sha256"] and cache_hits(self.run.sock) > hits,
              "expected original cache hit")
        self.run.proof["packet"] = packet.wire.hex()
        await self.request(9, "resources/list")
        listed = (await self.result(9))["resources"]
        check([item["uri"] for item in listed] == [self.uri("analyst")], "revoked source listed")
        return revoked, {"protocol": META["io.modelcontextprotocol/protocolVersion"],
                         "linuxSequence": [before, after], "subscriptionCancelled": True,
                         "offlineRead": offline, "offlineCacheHits": cache_delta, "review": review,
                         "rawCacheHitAfterRevocation": True,
                         "revokedReadDenied": True, "subscriptionEndedOnRevocation": True}


@asynccontextmanager
async def reader(run, span):
    config = run.store / "live.json"
    config.write_text(json.dumps({"root": run.root, "boot": run.boot, "span": span,
        "anchor": run.anchor, "view": str(run.store / "reviewer/view.json"),
        "socket": run.sock, "allow": ["analyst", "observer"]}))
    proc = await asyncio.create_subprocess_exec(
        ROOT.parent / "ndn-mcp-rs/target/debug/ndn-mcp", "--live", config,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    try:
        yield Reader(run, proc)
    finally:
        proc.stdin.close()
        try:
            await asyncio.wait_for(proc.wait(), 5)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise
    check(proc.returncode == 0, "MCP process failed")
