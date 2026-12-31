// Independent Node process. Peer identity is discovered over NDN.
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { createHash, randomBytes } from "node:crypto";
import { createRequire } from "node:module";
import { createInterface } from "node:readline/promises";
import { consume, produce } from "@ndn/endpoint";
import { invoke, localhostPrefix } from "@ndn/nfdmgmt";
import { UnixTransport } from "@ndn/node-transport";
import { Data, Interest, Name } from "@ndn/packet";
import { Decoder, Encoder } from "@ndn/tlv";

import { listen, syncName } from "./sync-peer.mjs";

const core = createRequire(import.meta.url)("../ndn-svs-rs/bindings/node");
const [socket, root, mode] = process.argv.slice(2);
const choices = ["monitor", "repeatMeasurement", "inspectSlowPath"];
const service = root + "/analyst";
const group = root + "/samples";
const sync = syncName(group);
const encode = (obj) => Buffer.from(Encoder.encode(obj));
const name = (uri) => encode(new Name(uri));
const digest = (wire) => createHash("sha256").update(wire).digest("hex");
const seed = randomBytes(32);
const publicKey = core.publicKey(seed);
const me = service + "/" + digest(publicKey);
const reportName = new Name(me + "/report");
const report = Promise.withResolvers();
const receiptName = new Name(me + "/receipt");
const receipt = Promise.withResolvers();

async function request(wanted, attempts = 2) {
  // Keep the same pending Interest token while the reviewer is thinking.
  // Let NDNts generate a fresh nonce on each encoding. Reusing the first
  // nonce causes NDNd to suppress later retransmissions as duplicates.
  const interest = Decoder.decode(core.interest(wanted, 1500), Interest);
  interest.nonce = undefined;
  return encode(await consume(interest, {
    retx: { interval: 750, randomize: 0, limit: attempts - 1 },
  }));
}

async function analyze(anchor) {
  const record = await request(name(root + "/reviewer/discover"));
  const authorize = action => JSON.parse(core.authorize(record, root, "reviewer", action,
    anchor, BigInt(Math.floor(Date.now() / 1000))));
  const claim = authorize("sync");
  const peer = claim.prefix;
  const pin = Buffer.from(claim.pin, "hex");
  const key = name(peer + "/KEY/run");
  async function fetch(wanted, attempts) {
    const wire = await request(wanted, attempts);
    const content = core.verifyData(wire, wanted, key, pin);
    return { content, hash: digest(wire) };
  }

  const plan = await listen(core, sync, name(me + "/KEY/run"), seed, name(peer), key, pin);
  authorize("samples");
  const inputs = [];
  const publisher = name(peer);
  const samples = [];
  for (const gap of plan.missing) {
    if (gap.nameTlv !== publisher.toString("hex")) throw Error("unexpected publisher");
    const first = BigInt(gap.first);
    const last = BigInt(gap.last);
    if (last - first + 1n > BigInt(8 - inputs.length)) throw Error("batch too large");
    for (let i = first; i <= last; i++) {
      const wanted = core.publicationName(publisher, name(group), BigInt(gap.boot), i);
      const sample = await fetch(wanted);
      const ms = JSON.parse(sample.content).latencyMs;
      if (!Number.isSafeInteger(ms) || ms < 0 || ms > 60000) throw Error("invalid sample");
      samples.push(ms);
      inputs.push(sample.hash);
    }
  }
  if (!inputs.length) throw Error("empty sample set");
  const manifest = JSON.parse((await fetch(name(peer + "/manifest"))).content);
  if (manifest.segments !== 3 || manifest.segments !== samples.length ||
      manifest.bytes !== 12288) throw Error("unexpected manifest size");
  const base = name(peer + "/observations");
  const blocks = await Promise.all(samples.map(async (peak, i) => {
    const wire = await request(core.segmentName(base, i));
    const block = core.verifySegment(wire, base, key, pin, i, manifest.segments - 1);
    if (block.length !== 4096 || Math.max(...block) !== peak) throw Error("invalid window");
    return block;
  }));
  const observationsSha256 = digest(Buffer.concat(blocks));
  if (manifest.sha256 !== observationsSha256) throw Error("object digest mismatch");
  const maxMs = Math.max(...samples);
  const recommendation = maxMs > 100 ? "investigate" : "normal";
  let followUp = maxMs > 100 ? "repeatMeasurement" : "monitor";
  if (mode === "on-device") {
    const answer = await promisify(execFile)(".build/bin/local-choice",
      ["analyst", samples.join(",")], { timeout: 25000, maxBuffer: 4096 });
    followUp = answer.stdout.trim().replace(/ \[end of text\]$/, "");
    if (!choices.includes(followUp)) throw Error("invalid local model decision");
  }
  const body = Buffer.from(JSON.stringify({ inputs, observationsSha256, maxMs, recommendation, followUp }));
  const wire = core.signData(encode(reportName), name(me + "/KEY/run"), body, seed, 60000);
  report.resolve(Decoder.decode(wire, Data));

  // The reviewer may still be verifying the report. Retry an unanswered Interest.
  const decision = await fetch(name(peer + "/decision"), mode === "on-device" ? 39 : 6);
  authorize("decision");
  const ack = JSON.parse(decision.content);
  if (!choices.includes(ack.followUp) || (maxMs <= 100) !== (ack.followUp === "monitor") ||
      ack.accepted !== true || ack.reportSha256 !== digest(wire)) {
    throw Error("invalid approval");
  }
  const ackWire = core.signData(encode(receiptName), name(me + "/KEY/run"),
    Buffer.from(JSON.stringify({ decisionSha256: decision.hash })), seed, 60000);
  receipt.resolve(Decoder.decode(ackWire, Data));
  console.log(JSON.stringify({
    discovered: peer, segments: blocks.length, bytes: manifest.bytes, observationsSha256,
    receipt: digest(ackWire),
    samples: inputs.length, epochs: plan.missing.length, maxMs, recommendation,
    advice: followUp, report: digest(wire), verifiedDecision: decision.hash,
  }));
}

const face = await UnixTransport.createFace({ addRoutes: ["/"] }, socket);
let grant;
const producer = produce(service, async (interest) => {
  if (interest.name.equals(new Name(service + "/discover"))) return grant;
  if (interest.name.equals(reportName)) return report.promise;
  if (interest.name.equals(receiptName)) return receipt.promise;
}, { concurrency: 4 });
const stdin = createInterface({ input: process.stdin });
try {
  for (const prefix of [new Name(service), sync]) {
    const response = await invoke("rib/register", { name: prefix }, { prefix: localhostPrefix });
    if (response.statusCode !== 200) throw Error("analyst registration failed");
  }
  const lines = stdin[Symbol.asyncIterator]();
  console.log(JSON.stringify({ pin: publicKey.toString("hex") }));
  const config = JSON.parse((await lines.next()).value);
  grant = Decoder.decode(Buffer.from(config.grant, "hex"), Data);
  console.log(JSON.stringify({ serving: true }));
  if ((await lines.next()).value !== "start") throw Error("missing start signal");
  await analyze(Buffer.from(config.anchor, "hex"));
  if ((await lines.next()).value !== "stop") throw Error("lost launcher before shutdown");
} finally {
  stdin.close();
  producer.close();
  face.close();
}
