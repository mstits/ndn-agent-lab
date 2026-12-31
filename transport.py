"""Async python-ndn transport with a Rust validator for every application packet."""
import hashlib
from dataclasses import dataclass

from ndn.app import NDNApp
from ndn.encoding import Name, parse_interest
from ndn.transport.stream_face import UnixFace
from ndn.types import InterestTimeout, ValidResult
import ndn_core


@dataclass(frozen=True)
class Evidence:
    content: bytes
    packet_sha256: str
    wire: bytes


def digest(wire):
    return hashlib.sha256(wire).hexdigest()


async def fetch(app: NDNApp, uri: str, signer: str, pin: bytes, lifetime_ms=1500) -> Evidence:
    name = Name.to_bytes(uri)
    key_name = Name.to_bytes(signer)
    verified = None

    async def validate(_name, _sig, context):
        nonlocal verified
        wire = bytes(context["raw_packet"])
        try:
            content = ndn_core.verify_data(wire, name, key_name, pin)
        except ValueError:
            return ValidResult.FAIL
        verified = Evidence(content, digest(wire), wire)
        return ValidResult.PASS

    for attempt in range(2):
        packet = ndn_core.interest(name, lifetime_ms)
        exact, params, _, _ = parse_interest(packet)
        try:
            await app.express_raw_interest(exact, params, packet, validate)
            if verified is None:
                raise PermissionError("Data did not pass validation")
            return verified
        except InterestTimeout:
            if attempt:
                raise


async def run_connected(sock, work):
    app = NDNApp(face=UnixFace(sock))
    result = None

    async def main():
        nonlocal result
        try:
            result = await work(app)
        finally:
            app.shutdown()

    await app.main_loop(main())
    return result
