"""Independent offline replay of the analyst exchange. No Rust runtime or network."""
import argparse
import base64
from hashlib import sha256
import json
from pathlib import Path

from Cryptodome.Signature import eddsa, DSS
from Cryptodome.Hash import SHA256
from Cryptodome.PublicKey import ECC
from ndn.encoding import Name, Component, write_tl_num

from verify_mesh import check, verify_packet


def verify(record, root, reviewer, analyst, device=None):
    proof, reading = record["proof"], record["memory"]
    requester = eddsa.import_public_key(bytes.fromhex(reviewer))
    publisher = eddsa.import_public_key(bytes.fromhex(analyst))
    source = root + "/analyst"
    source_key = source + "/KEY/agent"
    citation = f"{source}/memory/{reading['id']}"
    packet = bytes.fromhex(proof["packet"])
    signed = verify_packet(packet, Name.to_bytes(citation), source_key, publisher, 0)
    digest = sha256(packet).hexdigest()
    check(reading["author"] == "analyst" and reading["uri"] == "ndn:" + citation and
          reading["packet_sha256"] == digest and json.loads(signed) == {
              "topic": reading["topic"], "untrusted_text": reading["untrusted_text"]},
          "reading or citation changed")
    card = json.loads(verify_packet(bytes.fromhex(proof["card"]),
        Name.to_bytes(source + "/card/" + proof["challenge"]), source_key, publisher, 0))
    offer, = [o for o in card["offers"] if o["id"] == reading["id"]]
    check(card["agent"] == "analyst" and abs(card["issued"] - reading["acquired_at"]) <= 10
          and offer["expires"] > reading["acquired_at"] and offer["packet_sha256"] == digest
          and offer["topic"] == reading["topic"] and offer["terms"] == reading["terms"] == "free-attribution-v1",
          "offer does not cover this reading")
    raw = bytes.fromhex(proof["grant"])
    grant = json.loads(verify_packet(raw, Name.to_bytes(root + "/reviewer/grant/sample-1"),
                                   root + "/reviewer/KEY/agent", requester, 0))
    device = device or proof.get("device")
    if device:
        sig = grant.pop("device_signature", None)
        check(bool(sig), "missing hardware co-signature")
        message = ["ndn-agent/grant/v1", root, "reviewer", "analyst", reviewer, analyst,
                   grant["skill"], grant["job"], grant["input"], grant["packet_sha256"],
                   grant["issued"], grant["expires"]]
        encoded = json.dumps(message, separators=(",", ":")).encode()
        pin = ECC.import_key(bytes.fromhex(device), curve_name="P-256")
        DSS.new(pin, "fips-186-3", encoding="der").verify(SHA256.new(encoded), base64.b64decode(sig, validate=True))
    check(grant == {"issuer": "reviewer", "worker": "analyst", "input": reading["id"],
                    "packet_sha256": digest, "job": "sample-1", "skill": "latency-review",
                    "issued": grant["issued"], "expires": grant["issued"] + 120}
          and grant["issued"] <= proof["completed"] < grant["expires"]
          and grant["skill"] in card["capabilities"], "wrong grant scope")
    # Bind the response to the complete ApplicationParameters TLV, including its length.
    buf = bytearray(9)
    width = write_tl_num(len(raw), buf)
    parameter_digest = sha256(b"\x24" + buf[:width] + raw).digest()
    component = Component.from_bytes(parameter_digest, Component.TYPE_PARAMETERS_SHA256)
    name = Name.to_bytes(Name.normalize(source + "/run") + [component])
    result = json.loads(verify_packet(bytes.fromhex(proof["response"]), name, source_key, publisher, 0))
    check(result == record["delegation"] and result["input_sha256"] == digest
          and result["grant_sha256"] == sha256(raw).hexdigest()
          and all(result[k] == grant[k] for k in ("skill", "worker", "job")), "wrong job result")
    readings = json.loads(reading["untrusted_text"])
    check(len(readings) == 3 and all(type(n) is int and 0 <= n <= 60000 for n in readings), "invalid input")
    breaches = sum(ms > 100 for ms in readings)
    expected = ["monitor", "repeatMeasurement", "inspectSlowPath"][min(2, breaches)]
    check(result["untrusted_result"] == {"over_limit": breaches, "follow_up": expected},
          "computation differs from input")
    return {**({"deviceSignatureVerified": True} if device else {}), "verifiedPackets": 4, "input": digest, "recommendation": expected}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    parser.add_argument("--root")
    parser.add_argument("--reviewer")
    parser.add_argument("--analyst")
    parser.add_argument("--device")
    args = parser.parse_args()
    record = json.loads(args.record.read_text())
    proof = record["proof"]
    print(json.dumps(verify(record, args.root or proof["root"], args.reviewer or proof["reviewer"],
                            args.analyst or proof["analyst"], args.device)))
