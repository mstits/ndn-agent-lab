"""Two isolated NDNd instances, one per OS, joined by a mutual TLS stream."""
import argparse
import asyncio
from contextlib import asynccontextmanager, suppress
import ipaddress
import json
import os
from pathlib import Path
import platform
from functools import partial
import ssl
import subprocess
import sys
import tempfile

from forwarder import control, isolated_forwarder


def identity(directory, role):
    key = Path(directory, "link.key")
    cert = Path(directory, "link.crt")
    subprocess.run([
        "openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
        "-nodes", "-keyout", key, "-out", cert, "-days", "1",
        "-subj", f"/CN={role}.ndn.invalid",
        "-addext", f"subjectAltName=DNS:{role}.ndn.invalid",
        "-addext", "basicConstraints=critical,CA:FALSE",
        "-addext", "keyUsage=critical,digitalSignature",
    ], check=True, capture_output=True, timeout=10)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if role == "guest" else ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_cert_chain(cert, key)
    return ctx, cert.read_text()


async def pump(reader, writer, counts, direction):
    while chunk := await reader.read(16384):
        if getattr(counts, "observer", None) is not None:
            counts.observer(direction, chunk)
        counts[direction] += len(chunk)
        writer.write(chunk)
        await writer.drain()


def faces(sock, idle=False):
    return {row.split()[0].split("=")[1] for row in control(sock, "face-list").splitlines()
            if "remote=fd://" in row and (not idle or "in={0i 0d 0n 0B}" in row)}


def route(sock, before, prefix, *extra):
    ids = faces(sock, idle=True) - before
    if len(ids) != 1:
        raise RuntimeError("expected one new idle face")
    face = "face=" + ids.pop()
    for role in (prefix, *extra):
        control(sock, "route-add", "prefix=" + role, face)
    group = prefix.rsplit("/", 1)[0] + "/samples"
    control(sock, "strategy-set", "prefix=" + group, "strategy=/localhost/nfd/strategy/multicast/v=1")
    control(sock, "route-add", "prefix=" + group + "/v=3", face)
    return face


class Traffic(dict):
    """Stop forwarding before asking the far end to close its socket."""
    def __init__(self):
        super().__init__(sentBytes=0, receivedBytes=0)
        self.tasks = []

    def quiesce(self):
        for task in self.tasks:
            if task.done() and not task.cancelled():
                task.result()
        for task in self.tasks:
            task.cancel()


@asynccontextmanager
async def relay(sock, channel, prefix, *extra):
    before = faces(sock)
    local = await asyncio.open_unix_connection(sock)
    counts = Traffic()
    try:
        route(sock, before, prefix, *extra)
        counts.tasks = [asyncio.create_task(pump(local[0], channel[1], counts, "sentBytes")),
                        asyncio.create_task(pump(channel[0], local[1], counts, "receivedBytes"))]
        yield counts
        counts.quiesce()
    finally:
        for task in counts.tasks:
            task.cancel()
        await asyncio.gather(*counts.tasks, return_exceptions=True)
        for _, writer in (channel, local):
            writer.close()


def emit(**data):
    print(json.dumps(data), flush=True)


def listener_address():
    if os.getenv("NDN_CONTAINER") == "1":
        return "0.0.0.0", 6364
    return next(ip for ip in subprocess.check_output(["hostname", "-I"], text=True).split()
                if ipaddress.ip_address(ip).version == 4 and ipaddress.ip_address(ip).is_private), 0


async def guest(root):
    with tempfile.TemporaryDirectory() as directory, isolated_forwarder() as sock:
        ctx, cert = identity(directory, "guest")
        emit(cert=cert)
        ctx.load_verify_locations(cadata=json.loads(sys.stdin.readline())["cert"])
        address, port = listener_address()
        link = asyncio.get_running_loop().create_future()

        def accept(reader, writer):
            if link.done():
                writer.close()
            else:
                link.set_result((reader, writer))

        listener = await asyncio.start_server(accept, address, port, ssl=ctx, ssl_handshake_timeout=5)
        try:
            emit(address=address, port=listener.sockets[0].getsockname()[1])
            channel = await asyncio.wait_for(link, 15)
        finally:
            # wait_closed() also waits for active connections on Python 3.12.
            listener.close()
        async with relay(sock, channel, root + "/reviewer") as counts:
            emit(sock=sock, machine=platform.node(), os=platform.system())
            await asyncio.to_thread(sys.stdin.readline)
            emit(**counts)


def remote(machine, *args):
    if machine.startswith("docker:"):
        from container_lab import command
        return command(machine[7:], *args)
    return ["orb", "-m", machine, "-w", "/", "sh", "-ec",
            'cd "$HOME/ndn-lab/ndn-agent-lab"; exec "$@"', "runner", *args]


async def host(machine, sock, root, mode):
    from live import run_agents
    with tempfile.TemporaryDirectory() as directory:
        ctx, cert = identity(directory, "host")
        proc = await asyncio.create_subprocess_exec(
            *remote(machine, "python3", "machines.py", "--guest", root),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)

        async def receive():
            line = await asyncio.wait_for(proc.stdout.readline(), 20)
            if not line:
                raise RuntimeError("guest relay exited")
            return json.loads(line)

        try:
            ctx.load_verify_locations(cadata=(await receive())["cert"])
            proc.stdin.write((json.dumps({"cert": cert}) + "\n").encode())
            await proc.stdin.drain()
            address = await receive()
            if machine.startswith("docker:"):
                from container_lab import endpoint
                address["address"], address["port"] = endpoint(machine[7:])
            if not ipaddress.ip_address(address["address"]).is_private:
                raise ValueError("expected private guest address")
            channel = await asyncio.wait_for(asyncio.open_connection(
                address["address"], address["port"], ssl=ctx,
                server_hostname="guest.ndn.invalid"), timeout=10)
            async with relay(sock, channel, root + "/analyst") as sent:
                ready = await receive()
                review, analysis, reviewer, analyst = await run_agents(
                    sock, root, mode, analyst_sock=ready["sock"],
                    analyst_command=remote(machine, ".build/bin/node", "analyst.mjs"))
                sent.quiesce()
                proc.stdin.write(b"stop\n")
                await proc.stdin.drain()
                received = await receive()
                if not (sent["sentBytes"] == received["receivedBytes"] > 0 and
                        sent["receivedBytes"] == received["sentBytes"] > 0):
                    raise RuntimeError("inter-forwarder byte counts disagree")
                return {"host": platform.system(), "guest": ready["os"],
                        "models": {"mac": "Apple Foundation Models", "linux": "Qwen2.5-0.5B-Instruct Q4_K_M"}
                        if mode == "on-device" else {},
                        "link": "NDNLPv2 over TLS 1.3", "mac": sent, "linux": received,
                        "reviewer": review, "analyst": analysis}, reviewer, analyst
        finally:
            proc.stdin.close()
            with suppress(TimeoutError):
                await asyncio.wait_for(proc.wait(), 4)
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
            if proc.returncode:
                raise RuntimeError("guest relay failed to stop cleanly")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--guest", help=argparse.SUPPRESS)
    parser.add_argument("--machine", default="ndn-lab")
    parser.add_argument("--container", action="store_true", help="Launch an isolated local Docker analyst")
    parser.add_argument("--on-device", action="store_true", help="Local model inference on each OS")
    parser.add_argument("--save", type=Path, help="Keep signed report and decision in a new directory")
    args = parser.parse_args()
    if args.container:
        from container_lab import site
        from live import run
        with site(models=args.on_device) as container:
            result = asyncio.run(run("on-device" if args.on_device else "rules", save=args.save,
                                     exchange=partial(host, "docker:" + container)))
            print(json.dumps(dict(result, deployment="container"), indent=2))
    elif args.guest:
        asyncio.run(guest(args.guest))
    else:
        from live import run
        operation = run("on-device" if args.on_device else "rules", save=args.save,
                        exchange=partial(host, args.machine))
        print(json.dumps(asyncio.run(operation), indent=2))
