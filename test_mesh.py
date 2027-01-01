"""Independent packet and network-partition regression tests."""
import json
from pathlib import Path
import unittest

from mesh import ROLES, check_cut, converged
from verify_mesh import replay

EVIDENCE = Path(__file__).resolve().parent / "evidence"


class CutTests(unittest.TestCase):
    def setUp(self):
        self.before = {r: {p: 10 for p in ROLES} for r in ROLES}
        self.before["analyst"]["observer"] = 8
        self.partition = {}
        for r in ROLES:
            status = {}
            for p in ROLES:
                n = 10 if (p == "analyst") != (r == "analyst") else 16
                status[p] = {"delivered": n, "advertised": n}
            self.partition[r] = {"status": status, "pending": 0}

    def test_old_packets_can_drain_after_link_removal(self):
        self.assertEqual(check_cut(self.before, self.partition), 2)
        self.assertFalse(converged(self.partition))

    def test_even_an_announcement_of_a_new_remote_sequence_fails(self):
        self.partition["analyst"]["status"]["observer"]["advertised"] = 11
        with self.assertRaisesRegex(RuntimeError, "disconnected"):
            check_cut(self.before, self.partition)

    def test_healthy_site_must_keep_delivering(self):
        self.partition["reviewer"]["status"]["observer"]["delivered"] = 10
        with self.assertRaisesRegex(RuntimeError, "healthy"):
            check_cut(self.before, self.partition)


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.report = json.loads((EVIDENCE / "continuous.json").read_text())
        self.wire = (EVIDENCE / "continuous.ndn").read_bytes()

    def test_all_generations_verify_under_the_recorded_authority(self):
        self.assertEqual(replay(self.report, self.wire), self.report["independentCheck"])

    def test_different_issuer_and_bad_signature_are_rejected(self):
        altered = bytearray(self.wire)
        altered[150] ^= 1
        with self.assertRaises(ValueError):
            replay(self.report, bytes(altered))
        from ndn_core import public_key
        self.report["authority"] = public_key(bytes(range(32))).hex()
        with self.assertRaises(ValueError):
            replay(self.report, self.wire)

    def test_changed_rotation_policy_is_rejected(self):
        self.report["keySpan"] += 1
        with self.assertRaises(ValueError):
            replay(self.report, self.wire)


class FieldTests(unittest.TestCase):
    def setUp(self):
        self.record = json.loads((EVIDENCE / "lifecycle.json").read_text())
        self.anchor = self.record["proof"]["authority"]

    def test_model_input_matches_signed_packet(self):
        from verify_field import verify
        result = verify(self.record, self.anchor)
        self.assertEqual(result["verifiedInputMs"], self.record["mcp"]["review"]["latencyMs"])

    def test_changed_input_key_and_control_rejected(self):
        from verify_field import verify
        from ndn_core import public_key
        with self.assertRaises(ValueError):
            verify(self.record, public_key(bytes(range(32))).hex())
        self.record["mcp"]["review"]["latencyMs"][0] += 1
        with self.assertRaisesRegex(ValueError, "review inputs"):
            verify(self.record, self.anchor)
        self.record["mcp"]["review"]["latencyMs"][0] -= 1
        self.record["proof"]["controls"].reverse()
        with self.assertRaises(ValueError):
            verify(self.record, self.anchor)
