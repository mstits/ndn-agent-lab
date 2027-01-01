"""Run the container forwarder continuously while the inter-site link comes and goes."""
import asyncio
import json
import sys
import tempfile

from forwarder import isolated_forwarder
from machines import emit, faces, identity, listener_address, relay, route


async def command():
    line = await asyncio.to_thread(sys.stdin.readline)
    return json.loads(line) if line else {"op": "stop"}


async def serve(root):
    with isolated_forwarder() as sock:
        before = faces(sock)
        emit(socket=sock)
        if (await command())["op"] != "route":
            raise RuntimeError("expected route command")
        route(sock, before, root + "/analyst")
        emit(ready=True)
        while True:
            cmd = await command()
            if cmd["op"] == "stop":
                return
            if cmd["op"] != "connect":
                raise RuntimeError("expected connect command")
            with tempfile.TemporaryDirectory() as directory:
                ctx, cert = identity(directory, "guest")
                ctx.load_verify_locations(cadata=cmd["cert"])
                link = asyncio.get_running_loop().create_future()

                def accept(reader, writer, target=link):
                    if target.done():
                        writer.close()
                    else:
                        target.set_result((reader, writer))

                listener = await asyncio.start_server(accept, *listener_address(), ssl=ctx, ssl_handshake_timeout=5)
                try:
                    emit(cert=cert)
                    channel = await asyncio.wait_for(link, 15)
                finally:
                    listener.close()
                async with relay(sock, channel, root + "/reviewer", root + "/observer") as counts:
                    emit(ready=True)
                    cmd = await command()
                emit(**counts)
                if cmd["op"] == "stop":
                    return
                if cmd["op"] != "cut":
                    raise RuntimeError("expected disconnect command")


if __name__ == "__main__":
    asyncio.run(serve(sys.argv[1]))
