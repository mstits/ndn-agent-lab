"""Profile defaults and local cross-runtime interoperability without Docker."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import ndn_core
from agent_trial import CLI, client, local_node
from routing import automatic_call


class AgentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name) / "profile"
        subprocess.run([CLI, "init", self.home, "local", "/lab/trial"],
                       check=True, stdout=subprocess.DEVNULL)
        self.agent = ndn_core.Agent(self.home)

    async def test_memory_survives_cross_language_restarts(self):
        hit = self.agent.remember("Dock", "Delta is ready")
        self.assertEqual(local_node(self.home, "read", hit["id"]), hit)
        self.assertEqual(local_node(self.home, "remember", "Dock", "Delta is ready"), hit)
        self.assertEqual(self.agent.context("dock")["memories"], [hit])
        self.assertFalse(self.agent.discover()["agents"])
        async with client(self.home, []) as c:
            tools = (await c.request("tools/list"))["result"]["tools"]
            self.assertEqual(sorted(t["name"] for t in tools), ["ndn_prepare", "ndn_recall", "ndn_remember"])
            results = await c.call("ndn_recall", query="Delta")
            self.assertEqual(results["memories"], [hit])
            denied = await c.request("tools/call", name="ndn_acquire",
                                     arguments={"agent": "unlisted", "id": hit["id"]})
            self.assertTrue("error" in denied or denied["result"]["isError"])
            denied = await c.request("resources/read", uri="ndn:/other/" + hit["id"])
            self.assertIn("error", denied)
            extra = await c.request("tools/call", name="ndn_remember",
                arguments={"topic": "Dock", "text": "new", "publish": True})
            self.assertTrue("error" in extra or extra["result"]["isError"])
        async with client(self.home, []) as c:
            result = await c.request("resources/read", uri=hit["uri"])
            self.assertEqual(json.loads(result["result"]["contents"][0]["text"]), hit)

    async def test_inventory_and_search_are_separate(self):
        for i in range(7):
            self.agent.remember("Daily shifts", f"Observation {i}")
        self.assertEqual(len(self.agent.recall("shiftS")["memories"]), 5)
        async with client(self.home, []) as c:
            result = await c.request("resources/list")
            self.assertEqual(len(result["result"]["resources"]), 7)

    def test_automatic_selection_is_read_only(self):
        for name in ["ndn_federated", "ndn_remember", "ndn_delegate", "ndn_acquire", "ndn_context", "ndn_receive", "ndn_reputation", "unknown"]:
            self.assertIsNone(automatic_call({"tool": name}, "work", [{"name": name}]))
        self.assertIsNone(automatic_call({"tool": "ndn_discover"}, "work", []))
        self.assertEqual(automatic_call({"tool": "ndn_recall", "query": ""}, "work",
            [{"name": "ndn_recall"}])["arguments"], {"query": "work"})

    def test_private_profile_excludes_sharing_and_tampering(self):
        memory = self.agent.remember("Dock", "private")
        with self.assertRaises(ValueError):
            self.agent.delegate("local", "word-count", memory["id"], "job")
        self.assertFalse((self.home / "state.json").exists())
        state = self.home / "state.aes"
        data = bytearray(state.read_bytes())
        self.assertNotIn(b"private", data)
        data[-1] ^= 1
        state.write_bytes(data)
        with self.assertRaises(ValueError):
            self.agent.recall("Dock")
        with self.assertRaises(ValueError):
            self.agent.read(memory["id"])


class HandoffTests(unittest.TestCase):
    def setUp(self):
        from verify_handoff import verify
        path = Path(__file__).resolve().parent / "evidence/agents.json"
        self.record = json.loads(path.read_text())
        proof = self.record["proof"]
        self.verify = lambda: verify(self.record, proof["root"], proof["reviewer"], proof["analyst"])

    def test_signed_offer_input_grant_and_result(self):
        self.assertEqual(self.verify(), self.record["independentVerification"])

    def test_device_pin_is_checked_independently(self):
        from verify_handoff import verify
        from Cryptodome.PublicKey import ECC
        other = ECC.generate(curve="P-256").public_key().export_key(format="SEC1").hex()
        proof = self.record["proof"]
        with self.assertRaises(ValueError):
            verify(self.record, proof["root"], proof["reviewer"], proof["analyst"], other)

    def test_changed_recommendation_is_rejected(self):
        self.record["delegation"]["untrusted_result"]["follow_up"] = "monitor"
        with self.assertRaisesRegex(ValueError, "wrong job result"):
            self.verify()

    def test_changed_grant_is_rejected(self):
        proof = self.record["proof"]
        data = bytearray.fromhex(proof["grant"])
        data[-1] ^= 1
        proof["grant"] = data.hex()
        with self.assertRaises(ValueError):
            self.verify()
