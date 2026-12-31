"""Python reviewer. Only bootstrap coordinates and public pins arrive over stdio."""
import asyncio
import json
import os
import secrets
import sys
import time

from ndn.app_support.svs_v3 import encode_state_vector, publication_name
from ndn.encoding import Name
import ndn_core

from transport import digest, fetch, run_connected


CHOICES = ("monitor", "repeatMeasurement", "inspectSlowPath")


def assess(samples, advice):
    """The signed observations determine the permitted follow-up, even if models disagree."""
    if advice not in CHOICES:
        raise ValueError("unexpected advice")
    if max(samples) <= 100:
        return "monitor"
    return "repeatMeasurement" if advice == "monitor" else advice


async def choose(samples, proposal):
    proc = await asyncio.create_subprocess_exec(
        ".build/bin/local-choice", "reviewer", ",".join(map(str, samples)), proposal,
        stdout=asyncio.subprocess.PIPE)
    try:
        output, _ = await asyncio.wait_for(proc.communicate(), timeout=25)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    choice = output.decode().strip()
    if proc.returncode or choice not in CHOICES:
        raise ValueError("local reviewer failed")
    return choice


async def review(app, root, model):
    me, peer = root + "/reviewer", root + "/analyst"
    seed = secrets.token_bytes(32)
    key = Name.to_bytes(me + "/KEY/run")
    packets = {}
    decision = Name.to_bytes(me + "/decision")
    decision_sent = asyncio.Event()
    pending = None
    drop_first = os.getenv("NDN_LAB_DROP_FIRST_DECISION") == "1"
    attempts = 0

    def publish(name, content):
        name = Name.to_bytes(name)
        if name in packets:
            raise ValueError("publication name reused")
        packets[name] = ndn_core.sign_data(name, key, content, seed, 60000)
        return digest(packets[name])

    def answer_decision(reply):
        nonlocal attempts
        attempts += 1
        if drop_first and attempts == 1:
            return
        if reply(packets[decision]):
            decision_sent.set()

    def serve(name, _params, reply, _context):
        nonlocal pending
        name = Name.to_bytes(name)
        if name == decision and name not in packets:
            # Keep one outstanding Interest while checking the report.
            pending = reply
        elif name == decision:
            answer_decision(reply)
        elif name in packets:
            reply(packets[name])

    # Two history epochs in a finite snapshot. A fresh measurement varies the decision.
    boot = int(time.time())
    samples = [37, 58, (45 + secrets.randbelow(111)) if model else 132]
    hashes = []
    state = {}
    for (epoch, seq), latency in zip([(boot - 1, 1), (boot - 1, 2), (boot, 1)], samples, strict=True):
        name = publication_name(me, "/samples", epoch, seq)
        hashes.append(publish(name, json.dumps({"latencyMs": latency}).encode()))
        state[Name.to_bytes(me), epoch] = seq
    publish(me + "/state", bytes(encode_state_vector(state)))

    app.attach_handler(me, serve)
    if not await app.register(me):
        raise RuntimeError("failed to register reviewer route")
    print(json.dumps({"pin": ndn_core.public_key(seed).hex()}), flush=True)
    peer_pin = bytes.fromhex(await asyncio.to_thread(sys.stdin.readline))

    # The analyst will answer this outstanding Interest once it has verified the inputs.
    report = await fetch(app, peer + "/report", peer + "/KEY/run", peer_pin, 30000 if model else 1500)
    expected = {
        "inputs": hashes,
        "maxMs": max(samples),
        "recommendation": "investigate" if max(samples) > 100 else "normal",
    }
    body = json.loads(report.content)
    proposal = body.pop("followUp")
    if proposal not in CHOICES or body != expected:
        raise ValueError("report does not match signed measurements")
    advice = await choose(samples, proposal) if model else proposal
    choice = assess(samples, advice)
    verdict = {"accepted": True, "reportSha256": report.packet_sha256,
               "reviewerAdvice": advice, "followUp": choice}
    decision_hash = publish(decision, json.dumps(verdict).encode())
    if pending:
        answer_decision(pending)
    await asyncio.wait_for(decision_sent.wait(), timeout=5)
    receipt = await fetch(app, peer + "/receipt", peer + "/KEY/run", peer_pin)
    if json.loads(receipt.content) != {"decisionSha256": decision_hash}:
        raise ValueError("wrong delivery receipt")
    print(json.dumps({"verifiedReport": report.packet_sha256, "decision": decision_hash,
                      "verifiedReceipt": receipt.packet_sha256, "decisionAttempts": attempts,
                      "advice": advice, "followUp": choice, "latencyMs": samples}), flush=True)
    if (await asyncio.to_thread(sys.stdin.readline)).strip() != "stop":
        raise RuntimeError("lost launcher before shutdown")


if __name__ == "__main__":
    asyncio.run(run_connected(sys.argv[1], lambda app: review(app, sys.argv[2], sys.argv[3] == "on-device")))
