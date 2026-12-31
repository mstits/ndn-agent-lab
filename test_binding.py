import json
from pathlib import Path
import unittest

from Cryptodome.PublicKey import ECC
from Cryptodome.Signature import eddsa
from ndn.encoding import Name, parse_data, parse_interest
from ndn.security import Ed25519Checker
from ndn.types import ValidResult

import ndn_core as core
from demo import Producer, KEY

FIXTURE = Path(__file__).resolve().parent.parent / "ndn-svs-rs/interop/restart.json"


class BindingTests(unittest.IsolatedAsyncioTestCase):
    async def test_python_ndn_and_rust_interoperate_both_ways(self):
        name = Name.to_bytes("/lab/researcher/run")
        key = Name.to_bytes(KEY)
        payload = bytes(range(256))
        seed = bytes(range(32))
        packet = core.sign_data(name, key, payload, seed, 7000)
        parsed, meta, content, sig = parse_data(packet)
        self.assertEqual(Name.to_bytes(parsed), name)
        self.assertEqual(meta.freshness_period, 7000)
        self.assertEqual(bytes(content), payload)
        pin = eddsa.import_public_key(core.public_key(seed)).export_key(format="DER")
        self.assertEqual(await Ed25519Checker.from_key(KEY, pin)(parsed, sig), ValidResult.PASS)
        other = Producer()
        wire = other.sign(name, payload)
        raw = ECC.import_key(other.pin).export_key(format="raw")
        self.assertEqual(core.verify_data(wire, name, key, raw), payload)
        with self.assertRaises(ValueError):
            core.verify_data(wire, name, key, core.public_key(seed))

    def test_interest_and_native_vector(self):
        name = Name.to_bytes("/ndn/data")
        decoded, param, *_ = parse_interest(core.interest(name, 2500))
        self.assertEqual(Name.to_bytes(decoded), name)
        self.assertTrue(param.must_be_fresh)
        self.assertFalse(param.can_be_prefix)
        self.assertEqual(param.lifetime, 2500)
        fixture = json.loads(FIXTURE.read_text())
        local, peer = [bytes.fromhex(fixture["wire"][k]) for k in ("local", "remote")]
        plan = json.loads(core.reconcile_json(local, peer, fixture["now"]))
        self.assertEqual(plan, {"merged": fixture["wire"]["merged"], "missing": fixture["missing"]})

    def test_segment_and_final_component_match_python_ndn(self):
        from ndn.encoding import Component
        base, key = Name.to_bytes("/windows"), Name.to_bytes(KEY)
        seed = bytes(range(32))
        pin = core.public_key(seed)
        packet = core.sign_segment(base, key, b"window", seed, 255, 256)
        parsed, meta, _, _ = parse_data(packet)
        self.assertEqual(parsed[-1], Component.from_segment(255))
        self.assertEqual(meta.final_block_id, Component.from_segment(256))
        self.assertEqual(core.verify_segment(packet, base, key, pin, 255, 256), b"window")
        with self.assertRaises(ValueError):
            core.verify_segment(packet, base, key, pin, 255, 255)

    def test_discovery_scope_and_expiry(self):
        seed = bytes(range(32))
        authority = core.public_key(seed)
        pin = core.public_key(seed[::-1])
        grant = core.issue("/run", "reviewer", pin, seed, 10)
        claim = json.loads(core.authorize(grant, "/run", "reviewer", "sync", authority, 11))
        self.assertEqual(claim["pin"], pin.hex())
        for role, capability, ts in [("reviewer", "report", 10), ("analyst", "sync", 11),
                                     ("reviewer", "decision", 130)]:
            with self.assertRaises(ValueError):
                core.authorize(grant, "/run", role, capability, authority, ts)

    def test_sync_keeps_progress_after_invalid_input(self):
        sync = core.Sync(1250)
        vector = bytes.fromhex("c90fca0d0703080161d206d40102d60105")
        sync.publish(vector, 10)
        with self.assertRaises(ValueError):
            sync.observe(vector[:-1], 10)
        self.assertEqual(sync.poll(), vector)
        self.assertIsNone(sync.poll())
