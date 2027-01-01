"""One disposable non-root Linux site. Only an ephemeral loopback port is published."""
from contextlib import contextmanager
import secrets
import subprocess

IMAGE = "ndn-stream-lab:local"
PORT = 6364


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True, timeout=30).strip()


@contextmanager
def site(models=False):
    network = "ndn-" + secrets.token_hex(8)
    docker("network", "create", network)
    try:
        container = docker("run", "--rm", "-d", "--network", network,
                           "--read-only", "--tmpfs", "/tmp:rw,noexec,nosuid,size=128m",
                           "--security-opt", "no-new-privileges", "--cap-drop", "ALL",
                           "--pids-limit", "128", "--memory", "1g", "--cpus", "2",
                           "-p", f"127.0.0.1::{PORT}", "ndn-stream-lab:models" if models else IMAGE, "sleep", "infinity")
        try:
            yield container
        finally:
            docker("rm", "-f", container)
    finally:
        docker("network", "rm", network)


def command(container, *args):
    return ["docker", "exec", "-i", container, *map(str, args)]


def endpoint(container):
    addr, port = docker("port", container, f"{PORT}/tcp").rsplit(":", 1)
    if addr != "127.0.0.1":
        raise ValueError("expected a loopback-only interface")
    return addr, int(port)
