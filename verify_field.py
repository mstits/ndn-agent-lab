"""Check historical field evidence offline using python-ndn and PyCryptodome."""
import argparse
from datetime import UTC, datetime
from hashlib import sha256
import json
from pathlib import Path

from Cryptodome.PublicKey import ECC
from Cryptodome.Signature import eddsa
from ndn.app_support.security_v2 import parse_certificate
from ndn.app_support.svs_v3 import publication_name
from ndn.encoding import Name

from verify_mesh import check, verify_packet


def verify(report, anchor):
    root = report["namespace"]
    run = report["proof"]
    issuer = eddsa.import_public_key(bytes.fromhex(anchor))
    authority = root + "/KEY/authority"
    boot = run["boot"]
    reading, review = report["mcp"]["offlineRead"], report["mcp"]["review"]
    seq = report["membership"]["joined"]["observer"]["delivered"]
    generation = (seq - 1) // run["span"] + 1
    events = [("join", 0), ("revoke", generation), ("leave", 0)]
    for revision, (raw, (action, key)) in enumerate(zip(run["controls"], events, strict=True), 1):
        name = Name.to_bytes(f"{root}/control/{revision}")
        event = verify_packet(bytes.fromhex(raw), name, authority, issuer, 0)
        check(json.loads(event) == {"action": action, "role": "observer", "boot": boot,
              "revision": revision, "generation": key}, "unexpected administrative change")
    identity = root + "/observer"
    locator = f"{identity}/KEY/{generation}"
    name = Name.to_bytes(f"{locator}/issuer/v={generation}")
    cert = bytes.fromhex(run["certificate"])
    key = ECC.import_key(verify_packet(cert, name, authority, issuer, 2))
    pin = key.export_key(format="raw")
    check(key.curve == "Ed25519" and sha256(pin).hexdigest() == reading["public_key_sha256"],
          "wrong publisher key")
    validity = parse_certificate(cert).signature_info.validity_period
    when = datetime.fromtimestamp(run["readAt"], UTC).strftime("%Y%m%dT%H%M%S").encode()
    check(bytes(validity.not_before) <= when <= bytes(validity.not_after), "outside validity")
    wire = bytes.fromhex(run["packet"])
    packet_name = Name.to_bytes(publication_name(identity, root + "/samples", boot, seq))
    content = verify_packet(wire, packet_name, locator, key, 0)
    digest = sha256(wire).hexdigest()
    check(reading["key_name"] == locator and Name.to_bytes(reading["name"]) == packet_name,
          "wrong reported name")
    check(reading["untrusted_text"].encode() == content and
          digest == reading["packet_sha256"] == review["sourceSha256"], "evidence mismatch")
    sample = json.loads(content)
    check(sample["publisher"] == "observer" and sample["sequence"] == seq, "wrong observation")
    check(sample["latencyMs"] == review["latencyMs"], "review inputs do not match signed source")
    return {"verifiedInputMs": sample["latencyMs"], "packetSha256": digest,
            "revokedGeneration": generation, "removed": "observer"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    parser.add_argument("--anchor", help="trusted issuer key in hex, defaults to the recorded lab pin")
    args = parser.parse_args()
    report = json.loads(args.record.read_text())
    print(json.dumps(verify(report, args.anchor or report["proof"]["authority"])))
