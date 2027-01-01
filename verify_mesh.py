"""Independent check of a trusted run report and consecutive signed NDN packets."""
import argparse
from datetime import datetime, UTC
from hashlib import sha256
import json
from pathlib import Path

from Cryptodome.PublicKey import ECC
from Cryptodome.Signature import eddsa
from ndn.app_support.security_v2 import parse_certificate
from ndn.app_support.svs_v3 import publication_name
from ndn.encoding import Component, Name, parse_data, parse_tl_num


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def verify_packet(wire, expected, locator, key, content_type):
    check(0 < len(wire) <= 8800, "invalid packet size")
    name, meta, content, sig = parse_data(wire)
    check(Name.to_bytes(name) == expected, "packet out of order or misnamed")
    check((meta.content_type or 0) == content_type and (meta.freshness_period or 0) > 0, "wrong MetaInfo")
    check(sig.signature_info.signature_type == 5, "expected Ed25519")
    check(Name.to_bytes(sig.signature_info.key_locator.name) == Name.to_bytes(locator), "wrong locator")
    eddsa.new(key, "rfc8032").verify(b"".join(sig.signature_covered_part), bytes(sig.signature_value_buf))
    return bytes(content)


def verify(report, read):
    """Recreate the expected stream without using the Rust codec or verifier."""
    root, roles, span = report["namespace"], report["publishers"], report["keySpan"]
    issuer = eddsa.import_public_key(bytes.fromhex(report["authority"]))
    when = datetime.fromtimestamp(report["verifiedAt"], UTC).strftime("%Y%m%dT%H%M%S").encode()
    count, certs = 0, 0
    stream = sha256()
    pins = set()
    rows = report["replicas"]
    check(len(set(roles)) == len(roles) == 3 and set(rows) == set(roles), "incomplete group")
    for role in roles:
        identity = root + "/" + role
        expected = rows[role]["status"][role]
        check(0 < expected["delivered"] == expected["advertised"], "delivery gap")
        check(all(r["status"][role] == expected and not r["pending"] for r in rows.values()),
              "replicas disagree")
        digest = sha256()
        for seq in range(1, expected["delivered"] + 1):
            generation = (seq - 1) // span + 1
            locator = f"{identity}/KEY/{generation}"
            if (seq - 1) % span == 0:
                name = Name.to_bytes(Name.normalize(locator + "/issuer") + [Component.from_version(generation)])
                wire = read(name)
                key_der = verify_packet(wire, name, root + "/KEY/authority", issuer, 2)
                valid = parse_certificate(wire).signature_info.validity_period
                check(bytes(valid.not_before) <= when <= bytes(valid.not_after), "certificate outside validity")
                key = ECC.import_key(key_der)
                pin = key.export_key(format="raw")
                check(key.curve == "Ed25519" and pin not in pins, "unexpected or reused signing key")
                pins.add(pin)
                certs += 1
                stream.update(wire)
            name = Name.to_bytes(publication_name(identity, root + "/samples", report["boot"], seq))
            wire = read(name)
            payload = json.loads(verify_packet(wire, name, locator, key, 0))
            check(payload["publisher"] == role and payload["sequence"] == seq, "wrong publication")
            check(len(bytes.fromhex(payload["sample"])) == 16, "invalid observation")
            stream.update(wire)
            digest.update(sha256(wire).digest())
            count += 1
        check(generation == expected["certificates"], "certificate count mismatch")
        check(digest.hexdigest() == expected["digest"], "publication history mismatch")
    check(report["verifiedPerReplica"] == count, "wrong publication count")
    return {"publications": count, "certificates": certs, "archiveSha256": stream.hexdigest()}


def capture(report, directory, output):
    archive = bytearray()

    def read(name):
        wire = (directory / sha256(name).hexdigest()).read_bytes()
        if output:
            archive.extend(wire)
        return wire

    result = verify(report, read)
    if output:
        with output.open("xb") as file:
            file.write(archive)
    return result


def replay(report, archive):
    offset = 0

    def read(_name):
        nonlocal offset
        check(offset < len(archive) and archive[offset] == 6, "missing Data")
        size, n = parse_tl_num(archive, offset + 1)
        start = offset
        offset += 1 + n + size
        check(offset <= len(archive), "truncated Data")
        return archive[start:offset]

    actual = verify(report, read)
    check(offset == len(archive), "extra Data")
    check(report["independentCheck"] == actual, "archive differs from the recorded run")
    return actual


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    print(json.dumps(replay(json.loads(args.report.read_text()), args.archive.read_bytes())))
