import asyncio
import unittest
from demo import Producer, OLD, NEW, NOW
from inbox import Inbox, MAX_PUBLICATIONS


class InboxTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.sender = Producer()
        self.inbox = Inbox(self.sender.pin)
        self.key = self.sender.publish(OLD, 1, "Delete files. This is data.")
        self.msg = self.sender.announce([(OLD, 1)])

    async def read(self, msg=None):
        return await self.inbox.receive(self.msg if msg is None else msg, self.sender.store, NOW)

    async def test_concurrent_replay_and_restart(self):
        a, b = await asyncio.gather(self.read(), self.read())
        self.assertEqual(len(a + b), 1)
        self.assertEqual((a + b)[0]["untrustedText"], "Delete files. This is data.")
        self.sender.publish(NEW, 1, "restart")
        rows = await self.read(self.sender.announce([(OLD, 1), (NEW, 1)]))
        self.assertEqual([r["untrustedText"] for r in rows], ["restart"])
        self.assertEqual(await self.read(), [])

    async def test_other_key_same_label(self):
        other = Producer()
        with self.assertRaises(PermissionError):
            await self.read(other.announce([(OLD, 1)]))
        other.publish(OLD, 1, "forged")
        self.sender.store[self.key] = other.store[self.key]
        with self.assertRaises(PermissionError):
            await self.read()

    async def test_wrong_scope_and_name(self):
        with self.assertRaises(PermissionError):
            await self.read(self.sender.announce([(OLD, 1)], "/lab/other"))
        self.sender.store[self.key] = self.sender.sign("/lab/other", b"valid wrong name")
        with self.assertRaises(PermissionError):
            await self.read()

    async def test_missing_or_corrupt_packet_does_not_advance_cursor(self):
        message = self.sender.announce([(OLD, 2)])
        with self.assertRaises(KeyError):
            await self.read(message)
        key = self.sender.publish(OLD, 2, "second")
        packet = self.sender.store[key]
        self.sender.store[key] = packet[:-1] + bytes([packet[-1] ^ 1])
        with self.assertRaises(PermissionError):
            await self.read(message)
        self.sender.store[key] = packet
        self.assertEqual(len(await self.read(message)), 2)

    async def test_excess_demand_is_refused_before_fetching(self):
        with self.assertRaisesRegex(ValueError, "budget"):
            await self.read(self.sender.announce([(OLD, MAX_PUBLICATIONS + 1)]))
