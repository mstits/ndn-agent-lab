"""A disposable stock NDNd. Restrict management and traffic to one private Unix socket."""
import os
from contextlib import contextmanager
from pathlib import Path
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parent
BINARY = ROOT / ".build/bin/ndnd"


def control(sock: str, command: str, *args) -> str:
    return subprocess.check_output(
        [BINARY, "fw", command, *args],
        env={**os.environ, "NDN_CLIENT_TRANSPORT": "unix://" + sock},
        text=True, timeout=5,
    )


@contextmanager
def isolated_forwarder():
    if not BINARY.is_file():
        raise RuntimeError("Run ./setup.sh to build NDNd")
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="ndn-") as tmp:
        sock = Path(tmp, "fw.sock")
        config = Path(tmp, "fw.yml")
        config.write_text(f"""core:
  log_level: WARN
faces:
  tcp: {{enabled: false}}
  udp: {{enabled_unicast: false, enabled_multicast: false}}
  websocket: {{enabled: false}}
  http3: {{enabled: false}}
  unix: {{enabled: true, socket_path: "{sock}"}}
fw:
  threads: 2
tables:
  rib: {{readvertise_nlsr: false}}
  content_store: {{capacity: 128, admit: true, serve: true}}
""")
        process = subprocess.Popen([BINARY, "fw", "run", config], cwd=tmp)
        try:
            deadline = time.monotonic() + 5
            while not sock.is_socket():
                if process.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("NDNd failed to start")
                time.sleep(0.02)
            yield str(sock)
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
