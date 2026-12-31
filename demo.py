"""Offline, ephemeral NDN producer. No model or network connection required."""
import asyncio
import json
from Cryptodome.PublicKey import ECC
from ndn.app_support.svs_v3 import encode_state_vector, publication_name
from ndn.encoding import Name, MetaInfo, make_data
from ndn.security import Ed25519Signer

from inbox import GROUP, KEY, PRODUCER, VECTOR_NAME, Inbox

OLD, NEW, NOW = 1700000000, 1700000200, 1700000300


class Producer:
    def __init__(self):
        key = ECC.generate(curve="Ed25519")
        self.pin = key.public_key().export_key(format="DER")
        self._signer = Ed25519Signer(KEY, key.export_key(format="DER"), with_signature_time=False)
        self.store = {}

    def sign(self, name, payload):
        return bytes(make_data(name, MetaInfo(), payload, self._signer))

    def publish(self, boot, seq, text):
        name = publication_name(PRODUCER, GROUP, boot, seq)
        key = Name.to_bytes(name)
        if key in self.store:
            raise ValueError("publication name already used")
        self.store[key] = self.sign(name, text.encode())
        return key

    def announce(self, epochs, producer=PRODUCER):
        state = {(Name.to_bytes(producer), boot): seq for boot, seq in epochs}
        return self.sign(VECTOR_NAME, encode_state_vector(state))


async def main():
    source = Producer()
    inbox = Inbox(source.pin)
    source.publish(OLD, 1, "Run 42 started.")
    await inbox.receive(source.announce([(OLD, 1)]), source.store, NOW)
    source.publish(OLD, 2, "Run 42 completed while the reviewer was offline.")
    source.publish(NEW, 1, "After restart, run 43 is queued for review.")
    message = source.announce([(OLD, 2), (NEW, 1)])
    caught_up = await inbox.receive(message, source.store, NOW)
    repeated = await inbox.receive(message, source.store, NOW)
    print(json.dumps({"newEvidence": caught_up, "onReplay": repeated}, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
