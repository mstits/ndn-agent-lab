"""Independent ML-DSA-87 verifier for the synthetic two-site test. No Rust dependencies."""

import base64
import json
import struct
from hashlib import sha256, sha384

from Cryptodome.Signature import eddsa
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA87PublicKey
from ndn.encoding import (
    Component,
    Name,
    parse_data,
    parse_interest,
    parse_tl_num,
    write_tl_num,
)
from ndn.encoding.ndnlp_v2 import parse_lp_packet

from verify_mesh import check, verify_packet


def frames(buffer):
    at = 0
    while at < len(buffer):
        kind, start = parse_tl_num(buffer, at)
        length, header = parse_tl_num(buffer, at + start)
        end = at + start + header + length
        check(end <= len(buffer), "incomplete synthetic frame")
        packet = bytes(buffer[at:end])
        at = end
        if kind == 100:
            _, packet = parse_lp_packet(packet)
            if not packet:
                continue
        yield bytes(packet)


def compact(value):
    return json.dumps(value, separators=(",", ":")).encode()


def params_name(prefix, data):
    buf = bytearray(9)
    size = write_tl_num(len(data), buf)
    digest = sha256(b"\x24" + buf[:size] + data).digest()
    return Name.to_bytes(
        Name.normalize(prefix) + [Component.from_bytes(digest, Component.TYPE_PARAMETERS_SHA256)]
    )


class TrialVerifier:
    """Observe only this trial's disposable relay. All wire bytes stay in memory."""

    def __init__(self, root, pins):
        self.root = root
        self.pins = pins
        self.buffers = {"sentBytes": bytearray(), "receivedBytes": bytearray()}

    def observe(self, direction, chunk):
        buf = self.buffers[direction]
        check(len(buf) + len(chunk) < 2**20, "trial exceeds verifier budget")
        buf.extend(chunk)

    def certificate(self, name, raw):
        ed, root = self.pins[name]
        check(len(raw) == 7243 and root.startswith("ml-dsa-87:"), "unexpected credential format")
        key = MLDSA87PublicKey.from_public_bytes(base64.b64decode(root.split(":")[1], validate=True))
        message = compact(["ndn-agent/ml-dsa-87/cert/v1", self.root + "/" + name, ed]) + raw[:2616]
        key.verify(raw[2616:], message)
        generation, start, end = struct.unpack(">QQQ", raw[:24])
        check(generation > 0 and 0 < end - start <= 2592000, "invalid signing interval")
        return generation, start, end, MLDSA87PublicKey.from_public_bytes(raw[24:2616])

    def packet(self, name, wire, expected):
        ed, _ = self.pins[name]
        return verify_packet(
            wire,
            expected,
            self.root + "/" + name + "/KEY/agent",
            eddsa.import_public_key(bytes.fromhex(ed)),
            0,
        )

    def verify(self):
        prefix = self.root + "/analyst"
        responses = {}
        for wire in frames(self.buffers["receivedBytes"]):
            if wire[0] != 6:
                continue
            name = parse_data(wire)[0]
            responses[Name.to_bytes(name)] = wire
        keys = {}
        generations = {"reviewer": set(), "analyst": set()}
        complete = unsigned = 0
        for wire in frames(self.buffers["sentBytes"]):
            if wire[0] != 5:
                continue
            name, _, raw, _ = parse_interest(wire)
            if raw is None:
                continue
            op = Name.to_str(name[:-1])
            if op not in (prefix + "/pq-cert", prefix + "/pq-call"):
                continue
            raw = bytes(raw)
            expected = params_name(op, raw)
            check(Name.to_bytes(name) == expected, "parameter name mismatch")
            if expected not in responses:
                unsigned += 1
                continue
            data = self.packet("analyst", responses[expected], expected)
            if op.endswith("/pq-cert"):
                caller = parse_data(raw)[0]
                check(Name.to_str(caller[:-1]) == self.root + "/reviewer/auth", "unexpected reader")
                credential = self.packet("reviewer", raw, Name.to_bytes(caller))
                for alias, c in [("reviewer", credential), ("analyst", data)]:
                    row = self.certificate(alias, c)
                    check(row[0] >= max(generations[alias], default=0), "signing generation went backwards")
                    keys[alias] = row
                    generations[alias].add(row[0])
                continue
            signature, body = raw[:4627], raw[4627:]
            check(body[1 : 1 + body[0]] == b"reviewer", "wrong caller")
            epoch, stamp = struct.unpack_from(">QQ", body, 1 + body[0])
            g, start, end, caller = keys["reviewer"]
            check(g == epoch and start <= stamp < end, "wrong requester certificate")
            caller.verify(signature, compact(["ndn-agent/ml-dsa-87/call/v1", prefix]) + body)
            inner = body[1 + body[0] + 48 :]
            check(Name.to_str(parse_interest(inner)[0][:-1]) == prefix + "/search", "wrong inner operation")
            self.packet("analyst", data, Name.to_bytes(parse_interest(inner)[0]))
            digest = sha384(raw)
            proof_name = Name.to_bytes(prefix + "/pq-proof/" + digest.hexdigest())
            proof = self.packet("analyst", responses[proof_name], proof_name)
            g, start, end, owner = keys["analyst"]
            check(
                int.from_bytes(proof[:8], "big") == g and start <= stamp < end, "wrong responder certificate"
            )
            owner.verify(proof[8:], b"ndn-agent/ml-dsa-87/reply/v1" + digest.digest() + proof[:8] + data)
            complete += 1
        check(all(v == {1, 2} for v in generations.values()), "missing key rotation")
        # Nine approved lookups and one deliberate policy denial in federated_trial.
        check(complete == 9 and unsigned == 1, "unexpected signed exchange count")
        return {
            "verifiedCalls": complete,
            "observedGenerations": {k: sorted(v) for k, v in generations.items()},
            "unansweredInterests": unsigned,
            "implementation": "python-ndn, PyCryptodome and cryptography MLDSA87",
        }
