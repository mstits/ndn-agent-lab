// The Sync face sends Interests without expecting Data in response.
import { Forwarder, FwPacket } from "@ndn/fw";
import { Component, Interest, Name } from "@ndn/packet";
import { Encoder } from "@ndn/tlv";
import { pushable } from "@ndn/util";

export const syncName = group => new Name(group).append(new Component(54, Uint8Array.of(3)));

export async function listen(core, prefix, key, seed, publisher, peerKey, pin) {
  const engine = new core.Sync(1250);
  const expected = Buffer.from(Encoder.encode(prefix));
  const stream = pushable();
  const result = Promise.withResolvers();
  const now = () => BigInt(Math.floor(Date.now() / 1000));
  let timer;
  let stopped = false;
  async function tick() {
    try {
      const vector = engine.poll();
      if (vector) {
        const interest = new Interest(prefix, Interest.Lifetime(1000), Interest.MustBeFresh);
        interest.appParameters = core.signData(expected, key, vector, seed, 1000);
        await interest.updateParamsDigest();
        if (!stopped) stream.push(FwPacket.create(interest));
      }
      if (!stopped) timer = setTimeout(tick, engine.waitMs());
    } catch (err) {
      result.reject(err);
    }
  }
  const face = Forwarder.getDefault().addFace({
    rx: stream,
    async tx(packets) {
      for await (const packet of packets) {
        if (!FwPacket.isEncodable(packet) || !(packet.l3 instanceof Interest)) continue;
        const interest = packet.l3;
        if (!prefix.isPrefixOf(interest.name) || interest.name.length !== prefix.length + 1 ||
            !interest.appParameters) continue;
        try {
          await interest.validateParamsDigest(true);
          const state = core.verifyData(Buffer.from(interest.appParameters), expected, peerKey, pin);
          const plan = JSON.parse(core.reconcileJson(Buffer.from([201, 0]), state, now()));
          const gaps = plan.missing;
          if (!gaps.length || gaps.some(gap => gap.nameTlv !== publisher.toString("hex")) ||
              gaps.reduce((n, g) => n + BigInt(g.last) - BigInt(g.first) + 1n, 0n) > 8n) continue;
          engine.observe(state, now());
          result.resolve(plan);
          break;
        } catch {
          // Ignore invalid or unauthorized announcements until the deadline.
        }
      }
    },
  }, { describe: "SVS", routeCapture: false });
  face.addRoute(prefix);
  const deadline = setTimeout(() => result.reject(Error("no valid SVS announcement")), 5000);
  try {
    await tick();
    return await result.promise;
  } finally {
    stopped = true;
    clearTimeout(timer);
    clearTimeout(deadline);
    stream.stop();
    face.close();
  }
}
