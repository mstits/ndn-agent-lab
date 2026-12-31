"""SVS v3 outer Interests. The Rust core owns merge and suppression state."""
import asyncio
import json
import os
import time

from ndn.app import pass_all
from ndn.encoding import Component, Name
import ndn_core


class Publisher:
    def __init__(self, app, group, state, key, seed):
        self.app = app
        self.prefix = Name.normalize(group) + [Component.from_version(3)]
        self.name = Name.to_bytes(self.prefix)
        self.state, self.key, self.seed = state, key, seed
        self.engine = ndn_core.Sync(1250)
        self.peer = None
        self.timer = None
        self.attempts = 0
        self.heard = 0

    async def register(self):
        # NDNApp checks the outer parameter digest. Validate the inner Data
        # and the permitted vector separately before modifying sync state.
        self.app.attach_handler(self.prefix, self.receive, pass_all)
        if not await self.app.register(self.prefix):
            raise RuntimeError("Sync route registration failed")

    def start(self, peer_key, peer_pin):
        self.peer = peer_key, peer_pin
        self.engine.publish(self.state, int(time.time()))
        self.tick()

    def receive(self, name, params, _reply, _context):
        if (not self.peer or not params or name[:-1] != self.prefix or
                Component.get_type(name[-1]) != Component.TYPE_PARAMETERS_SHA256):
            return
        try:
            vector = ndn_core.verify_data(bytes(params), self.name, *self.peer)
            now = int(time.time())
            # This analyst may echo known progress, never advance the producer.
            plan = json.loads(ndn_core.reconcile_json(self.state, vector, now))
            if plan["missing"] or plan["merged"] != self.state.hex():
                return
            self.engine.observe(vector, now)
        except ValueError:
            return
        self.heard += 1
        self.tick()

    def tick(self):
        self.close()
        vector = self.engine.poll()
        if vector is not None:
            self.attempts += 1
            if self.attempts != 1 or os.getenv("NDN_LAB_DROP_FIRST_SYNC") != "1":
                data = ndn_core.sign_data(self.name, self.key, vector, self.seed, 1000)
                self.app.express(self.prefix, pass_all, app_param=data, signer=None,
                                 lifetime=1000, no_response=True)
        self.timer = asyncio.get_running_loop().call_later(self.engine.wait_ms() / 1000, self.tick)

    def close(self):
        if self.timer:
            self.timer.cancel()
            self.timer = None
