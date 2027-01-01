"""Check the public capability description against a new, disposable MCP profile."""

import json
import subprocess
import tempfile
from pathlib import Path

LAB = Path(__file__).resolve().parent


def output(*argv):
    return json.loads(subprocess.check_output(argv, cwd=LAB, text=True))


def call(command, protocol, tool, arguments):
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": tool,
            "arguments": arguments,
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": protocol,
                "io.modelcontextprotocol/clientCapabilities": {},
                "io.modelcontextprotocol/clientInfo": {
                    "name": "discovery-test",
                    "version": "1",
                },
            },
        },
    }
    reply = subprocess.check_output(
        command, input=json.dumps(request) + "\n", cwd=LAB, timeout=30, text=True
    )
    message = json.loads(reply)
    assert message["id"] == 1 and not message["result"].get("isError")
    return message["result"]["structuredContent"]


def check(profile):
    info = output("./agent", "describe", "--profile", profile)
    assert not profile.exists()
    assert info == json.loads((LAB / "capabilities.json").read_text())
    assert info["install"] == ["./install", "--profile", "<profile>"]
    assert info["demo"] == ["./agent", "demo"]
    status = output("./install", "--profile", profile)
    assert not info["peersEnabledByDefault"] and not status["searchPeers"]
    mcp = info["mcp"]
    assert mcp["inspect"] == ["./agent", "tools", "--profile", "<profile>"]
    assert mcp["launch"] == ["./agent", "serve", "--profile", "<profile>"]
    actual = output("./agent", "tools", "--profile", profile)
    assert actual["protocol"] == status["protocol"] == mcp["protocolVersion"]
    catalog = {tool["name"]: tool for tool in actual["tools"]}
    assert set(catalog) == {tool["name"] for tool in mcp["freshProfileTools"]}
    for expected in mcp["freshProfileTools"]:
        tool = catalog[expected["name"]]
        assert sorted(tool["inputSchema"]["required"]) == sorted(expected["required"])
        for hint in ("readOnly", "openWorld"):
            assert tool["annotations"][hint + "Hint"] is expected[hint]

    # Start a new server for each request so a process cache cannot satisfy the test.
    command = ["./agent", "serve", "--profile", profile]
    example = info["retrieval"]
    query = example["arguments"]
    protocol = actual["protocol"]
    assert not call(command, protocol, example["tool"], query)["evidence"]
    note = {
        "topic": "Vehicle service",
        "text": "Replace worn automobile tyres at the garage.",
    }
    saved = call(command, protocol, "ndn_remember", note)
    assert saved[example["textField"]] == note["text"]
    assert all(saved[key] for key in example["citationFields"])
    assert (
        saved["uri"].startswith("ndn:")
        and len(bytes.fromhex(saved["packet_sha256"])) == 32
    )
    assert call(command, protocol, "ndn_recall", {"query": "garage"})["memories"] == [
        saved
    ]
    assert call(command, protocol, example["tool"], query)["evidence"] == [saved]
    assert not call(command, protocol, example["tool"], {"query": "Moons of Jupiter"})[
        "evidence"
    ]
    print(
        "Verified fresh tools, permissions, empty memory, write, recall, citation and abstention"
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as root:
        check(Path(root) / "reader")
