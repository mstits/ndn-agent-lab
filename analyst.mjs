// Independent Node process. The launcher supplies only a namespace, socket and peer key.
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

const core = createRequire(import.meta.url)("../ndn-svs-rs/bindings/node");
const [socket, root, mode] = process.argv.slice(2);
const choices = ["monitor", "repeatMeasurement", "inspectSlowPath"];
const me = root + "/analyst";
const peer = root + "/reviewer";
const encode = (obj) => Buffer.from(Encoder.encode(obj));
const name = (uri) => encode(new Name(uri));
const digest = (wire) => createHash("sha256").update(wire).digest("hex");
const seed = randomBytes(32);
const reportName = new Name(me + "/report");
const report = Promise.withResolvers();
const receiptName = new Name(me + "/receipt");
const receipt = Promise.withResolvers();

async function analyze(pin) {
  async function fetch(wanted, lifetime = 1500) {
    const interest = Decoder.decode(core.interest(wanted, lifetime), Interest);
    const data = await consume(interest, { retx: 1 });
    const wire = encode(data);
    const content = core.verifyData(wire, wanted, name(peer + "/KEY/run"), pin);
    return { content, hash: digest(wire) };
  }

  const state = await fetch(name(peer + "/state"));
  const now = BigInt(Math.floor(Date.now() / 1000));
  const plan = JSON.parse(core.reconcileJson(Buffer.from([201, 0]), state.content, now));
  const inputs = [];
  const publisher = name(peer);
  const samples = [];
  for (const gap of plan.missing) {
    if (gap.nameTlv !== publisher.toString("hex")) throw Error("unexpected publisher");
    const first = BigInt(gap.first);
    const last = BigInt(gap.last);
    if (last - first + 1n > BigInt(8 - inputs.length)) throw Error("batch too large");
    for (let i = first; i <= last; i++) {
      const wanted = core.publicationName(publisher, name("/samples"), BigInt(gap.boot), i);
      const sample = await fetch(wanted);
      const ms = JSON.parse(sample.content).latencyMs;
      if (!Number.isSafeInteger(ms) || ms < 0 || ms > 60000) throw Error("invalid sample");
      samples.push(ms);
      inputs.push(sample.hash);
    }
  }
  if (!inputs.length) throw Error("empty sample set");
  const maxMs = Math.max(...samples);
  const recommendation = maxMs > 100 ? "investigate" : "normal";
  let followUp = maxMs > 100 ? "repeatMeasurement" : "monitor";
  if (mode === "on-device") {
    const answer = await promisify(execFile)(".build/bin/local-choice",
      ["analyst", samples.join(",")], { timeout: 25000, maxBuffer: 4096 });
    followUp = answer.stdout.trim();
    if (!choices.includes(followUp)) throw Error("invalid local model decision");
  }
  const body = Buffer.from(JSON.stringify({ inputs, maxMs, recommendation, followUp }));
  const wire = core.signData(encode(reportName), name(me + "/KEY/run"), body, seed, 60000);
  report.resolve(Decoder.decode(wire, Data));

  // The reviewer may still be verifying the report. Retry an unanswered Interest.
  const decision = await fetch(name(peer + "/decision"), mode === "on-device" ? 30000 : 1500);
  const ack = JSON.parse(decision.content);
  if (!choices.includes(ack.followUp) || (maxMs <= 100) !== (ack.followUp === "monitor") ||
      ack.accepted !== true || ack.reportSha256 !== digest(wire)) {
    throw Error("invalid approval");
  }
  const ackWire = core.signData(encode(receiptName), name(me + "/KEY/run"),
    Buffer.from(JSON.stringify({ decisionSha256: decision.hash })), seed, 60000);
  receipt.resolve(Decoder.decode(ackWire, Data));
  console.log(JSON.stringify({
    receipt: digest(ackWire),
    samples: inputs.length, epochs: plan.missing.length, maxMs, recommendation,
    advice: followUp, report: digest(wire), verifiedDecision: decision.hash,
  }));
}

const face = await UnixTransport.createFace({ addRoutes: ["/"] }, socket);
const producer = produce(me, async (interest) => {
  if (interest.name.equals(reportName)) return report.promise;
  if (interest.name.equals(receiptName)) return receipt.promise;
}, { concurrency: 4 });
const stdin = createInterface({ input: process.stdin });
try {
  const response = await invoke("rib/register", { name: new Name(me) }, { prefix: localhostPrefix });
  if (response.statusCode !== 200) throw Error("analyst registration failed");
  console.log(JSON.stringify({ pin: core.publicKey(seed).toString("hex") }));
  const lines = stdin[Symbol.asyncIterator]();
  const { value } = await lines.next();
  await analyze(Buffer.from(value, "hex"));
  if ((await lines.next()).value !== "stop") throw Error("lost launcher before shutdown");
} finally {
  stdin.close();
  producer.close();
  face.close();
}
