// Register a producer on the incoming Unix face of the lab's NDNd forwarder.
import { consume } from "@ndn/endpoint";
import { Component, digestSigning, Interest, Name, SignedInterestPolicy } from "@ndn/packet";
import { Decoder, Encoder } from "@ndn/tlv";

const command = new Name("/localhost/nfd/rib/register");
const signer = new SignedInterestPolicy(
  SignedInterestPolicy.Nonce(), SignedInterestPolicy.Time(),
).makeSigner(digestSigning);
const ControlResponse = 0x65;
const StatusCode = 0x66;
const StatusText = 0x67;
const ControlParameters = 0x68;

function field(decoder, type) {
  const item = decoder.read();
  if (item.type !== type) throw Error("unexpected NDNd registration response");
  return item;
}

export async function registerLocal(prefix, send = consume) {
  const params = Encoder.encode([ControlParameters, prefix]);
  const interest = new Interest(command.append(new Component(8, params)));
  await signer.sign(interest);
  const data = await send(interest);
  if (!data.name.equals(interest.name)) throw Error("registration reply name mismatch");

  const packet = new Decoder(data.content);
  const response = field(packet, ControlResponse).vd;
  packet.throwUnlessEof();
  const status = field(response, StatusCode).nni;
  field(response, StatusText);
  if (status !== 200) throw Error(`NDNd rejected route registration (${status})`);
  const route = field(response, ControlParameters).vd;
  response.throwUnlessEof();
  if (!route.decode(Name).equals(prefix)) throw Error("registered a different prefix");
  // NDNd appends the assigned face, origin, cost and flags after Name.
  while (!route.eof) {
    if (route.read().type === 7) throw Error("duplicate registered prefix");
  }
}
