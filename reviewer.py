"""Python reviewer. Discover the analyst using the run authority's public key."""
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
from sync_peer import Publisher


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
    seed = secrets.token_bytes(32)
    pin = ndn_core.public_key(seed)
    prefix = root + "/reviewer"
    me = prefix + "/" + digest(pin)
    group = root + "/samples"
    base = Name.to_bytes(me + "/observations")
    segment_one = ndn_core.segment_name(base, 1)
    segment_requests = 0
    key = Name.to_bytes(me + "/KEY/run")
    packets = {}
    decision = Name.to_bytes(me + "/decision")
    decision_sent = asyncio.Event()
    pending = None
    drop_first = os.getenv("NDN_LAB_DROP_FIRST_DECISION") == "1"
    attempts = 0
    requests = 0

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
        nonlocal pending, segment_requests, requests
        name = Name.to_bytes(name)
        if name == segment_one:
            segment_requests += 1
            if segment_requests == 1 and os.getenv("NDN_LAB_DROP_FIRST_SEGMENT") == "1":
                return
        if name == decision:
            requests += 1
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
    # The samples summarize three 4 KiB windows of synthetic measurements.
    # Check the exact object digest as well as each segment signature.
    windows = [bytes((j % peak for j in range(4095))) + bytes([peak]) for peak in samples]
    object_hash = digest(b"".join(windows))
    for index, block in enumerate(windows):
        packets[ndn_core.segment_name(base, index)] = ndn_core.sign_segment(
            base, key, block, seed, index, len(windows) - 1)
    publish(me + "/manifest", json.dumps({"segments": len(windows), "bytes": 12288,
                                         "sha256": object_hash}).encode())
    hashes = []
    state = {}
    for (epoch, seq), latency in zip([(boot - 1, 1), (boot - 1, 2), (boot, 1)], samples, strict=True):
        name = publication_name(me, group, epoch, seq)
        hashes.append(publish(name, json.dumps({"latencyMs": latency}).encode()))
        state[Name.to_bytes(me), epoch] = seq
    publisher = Publisher(app, group, bytes(encode_state_vector(state)), key, seed)
    app.attach_handler(prefix, serve)
    if not await app.register(prefix):
        raise RuntimeError("failed to register reviewer route")
    await publisher.register()
    print(json.dumps({"pin": pin.hex()}), flush=True)
    config = json.loads(await asyncio.to_thread(sys.stdin.readline))
    anchor = bytes.fromhex(config["anchor"])
    packets[Name.to_bytes(prefix + "/discover")] = bytes.fromhex(config["grant"])
    print(json.dumps({"serving": True}), flush=True)
    if (await asyncio.to_thread(sys.stdin.readline)).strip() != "start":
        raise RuntimeError("missing start signal")
    record = await fetch(app, root + "/analyst/discover", root + "/KEY/authority", anchor)
    claim = json.loads(ndn_core.authorize(record.wire, root, "analyst", "report", anchor, int(time.time())))
    peer, peer_pin = claim["prefix"], bytes.fromhex(claim["pin"])
    ndn_core.authorize(record.wire, root, "analyst", "sync", anchor, int(time.time()))
    publisher.start(Name.to_bytes(peer + "/KEY/run"), peer_pin)

    # The analyst will answer this outstanding Interest once it has verified the inputs.
    report = await fetch(app, peer + "/report", peer + "/KEY/run", peer_pin, 35000 if model else 6500)
    expected = {
        "inputs": hashes, "observationsSha256": object_hash,
        "maxMs": max(samples),
        "recommendation": "investigate" if max(samples) > 100 else "normal",
    }
    body = json.loads(report.content)
    proposal = body.pop("followUp")
    if proposal not in CHOICES or body != expected:
        raise ValueError("report does not match signed measurements")
    if os.getenv("NDN_LAB_SLOW_REVIEW") == "1":
        # Regression test for a decision that spans multiple retransmissions.
        await asyncio.sleep(1.8)
    advice = await choose(samples, proposal) if model else proposal
    choice = assess(samples, advice)
    verdict = {"accepted": True, "reportSha256": report.packet_sha256,
               "reviewerAdvice": advice, "followUp": choice}
    decision_hash = publish(decision, json.dumps(verdict).encode())
    if pending:
        answer_decision(pending)
    await asyncio.wait_for(decision_sent.wait(), timeout=5)
    ndn_core.authorize(record.wire, root, "analyst", "receipt", anchor, int(time.time()))
    receipt = await fetch(app, peer + "/receipt", peer + "/KEY/run", peer_pin)
    if json.loads(receipt.content) != {"decisionSha256": decision_hash}:
        raise ValueError("wrong delivery receipt")
    publisher.close()
    print(json.dumps({"discovered": peer, "syncAttempts": publisher.attempts,
                      "syncReceived": publisher.heard, "middleSegmentRequests": segment_requests,
                      "verifiedReport": report.packet_sha256, "decision": decision_hash,
                      "verifiedReceipt": receipt.packet_sha256, "decisionAttempts": attempts,
                      "decisionRequests": requests,
                      "advice": advice, "followUp": choice, "latencyMs": samples}), flush=True)
    if (await asyncio.to_thread(sys.stdin.readline)).strip() != "stop":
        raise RuntimeError("lost launcher before shutdown")


if __name__ == "__main__":
    asyncio.run(run_connected(sys.argv[1], lambda app: review(app, sys.argv[2], sys.argv[3] == "on-device")))
