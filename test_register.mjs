import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { digestSigning, Interest, Name } from "@ndn/packet";
import { Decoder, Encoder, NNI } from "@ndn/tlv";
import { registerLocal } from "./register.mjs";
import { syncName } from "./sync-peer.mjs";

function reply(name, prefix, status = 200) {
  return {
    name,
    content: Encoder.encode([0x65, [0x66, NNI(status)], [0x67, new Uint8Array()],
      [0x68, prefix, [0x69, NNI(7)]]]),
  };
}

test("register both the service and the typed Sync prefix on the incoming face", async () => {
  for (const prefix of [new Name("/lab/analyst"), syncName("/lab/samples")]) {
    await registerLocal(prefix, async (request) => {
      const wire = Decoder.decode(Encoder.encode(request), Interest);
      await digestSigning.verify(wire);
      assert.ok(wire.sigInfo.nonce.length > 0);
      assert.ok(wire.sigInfo.time > 0);
      assert.ok(wire.name.getPrefix(4).equals(new Name("/localhost/nfd/rib/register")));
      assert.equal(wire.name.at(4).type, 8);
      assert.deepEqual(wire.name.at(4).value, Encoder.encode([0x68, prefix]));
      return reply(wire.name, prefix);
    });
  }
});

test("registration requires success for the requested name and prefix", async () => {
  const prefix = new Name("/lab/analyst");
  const other = new Name("/lab/other");
  await assert.rejects(registerLocal(prefix, i => reply(i.name, prefix, 410)), /410/);
  await assert.rejects(registerLocal(prefix, () => reply(other, prefix)), /reply name/);
  await assert.rejects(registerLocal(prefix, i => reply(i.name, other)), /different prefix/);
  await assert.rejects(registerLocal(prefix, i => reply(i.name, [prefix, other])), /duplicate/);
  await assert.rejects(registerLocal(prefix, i => ({ name: i.name, content: Uint8Array.of(0x65, 7) })));
});

test("the lab lockfile excludes the retired Ed25519 polyfill", () => {
  const lock = JSON.parse(readFileSync(new URL("package-lock.json", import.meta.url)));
  for (const path of Object.keys(lock.packages)) {
    assert.ok(!path.endsWith("node_modules/@yoursunny/webcrypto-ed25519"), path);
  }
});
