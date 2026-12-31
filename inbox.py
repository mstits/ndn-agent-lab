"""Local, read-only delivery of verified publications to an agent host."""
import asyncio
import hashlib
import json

from ndn_core import reconcile_json

from ndn.app_support.svs_v3 import encode_state_vector, publication_name
from ndn.encoding import Component, Name, parse_data
from ndn.security import Ed25519Checker
from ndn.types import ValidResult

GROUP = "/lab/review"
PRODUCER = "/lab/researcher"
KEY = PRODUCER + "/KEY/demo"
VECTOR_NAME = Name.normalize(GROUP) + [Component.from_version(3)]
MAX_PUBLICATIONS = 8
MAX_PACKET = 8800


class Inbox:
    """One configured publisher in one group. The caller supplies the trusted key."""

    def __init__(self, public_key_der: bytes):
        self._check = Ed25519Checker.from_key(KEY, public_key_der)
        self._pin = hashlib.sha256(public_key_der).hexdigest()
        self._delivered = {}
        self._lock = asyncio.Lock()

    async def _open(self, wire, expected):
        if len(wire) > MAX_PACKET:
            raise ValueError("packet over budget")
        name, _, content, sig = parse_data(wire)
        if Name.to_bytes(name) != Name.to_bytes(expected):
            raise PermissionError("unexpected data name")
        info = sig.signature_info
        if (not info or not info.key_locator or not info.key_locator.name or
                Name.to_bytes(info.key_locator.name) != Name.to_bytes(KEY) or
                await self._check(name, sig) != ValidResult.PASS):
            raise PermissionError("unauthorized signature")
        if content is None:
            raise ValueError("missing content")
        return bytes(content)

    async def receive(self, announcement: bytes, store: dict[bytes, bytes], now: int):
        """Return evidence records. Commit the in-memory checkpoint only on complete success."""
        async with self._lock:
            vector = await self._open(announcement, VECTOR_NAME)
            local = encode_state_vector(self._delivered)
            plan = json.loads(reconcile_json(bytes(local), vector, now))
            updates = []
            size = 0
            for gap in plan["missing"]:
                node = bytes.fromhex(gap["nameTlv"])
                if node != Name.to_bytes(PRODUCER):
                    raise PermissionError("publisher may only announce its own progress")
                first, last = int(gap["first"]), int(gap["last"])
                size += last - first + 1
                if size > MAX_PUBLICATIONS:
                    raise ValueError("batch exceeds publication budget")
                updates.append((node, int(gap["boot"]), first, last))

            pending = self._delivered.copy()
            records = []
            for node, boot, first, last in updates:
                for seq in range(first, last + 1):
                    name = publication_name(PRODUCER, GROUP, boot, seq)
                    packet = store[Name.to_bytes(name)]
                    body = await self._open(packet, name)
                    records.append({
                        "name": Name.to_str(name),
                        "signerKey": KEY,
                        "pinnedKeySha256": self._pin,
                        "packetSha256": hashlib.sha256(packet).hexdigest(),
                        "untrustedText": body.decode("utf-8"),
                    })
                pending[node, boot] = last
            self._delivered = pending
            return records
