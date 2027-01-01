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
