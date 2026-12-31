"""Validate the actual Rust client/server wire transcript against the published MCP schema."""
import asyncio
import hashlib
import json
from pathlib import Path
import tempfile

from jsonschema import Draft202012Validator

from live import run

METHODS = {"server/discover": "Discover", "tools/list": "ListTools",
           "tools/call": "CallTool", "resources/list": "ListResources",
           "resources/read": "ReadResource"}
SCHEMA_SHA256 = "5f1f428cc8902fd3c3ecacf35dba3c1befe968a37767cc5e25d035764981f039"


def main():
    schema = Path(__file__).parent.joinpath(".build/schema.json").read_bytes()
    if hashlib.sha256(schema).hexdigest() != SCHEMA_SHA256:
        raise ValueError("schema differs from the reviewed 2026-07-28 revision")
    schema = json.loads(schema)
    with tempfile.TemporaryFile() as log:
        asyncio.run(run(trace=log))
        log.seek(0)
        messages = [json.loads(line) for line in log]
    methods = set()
    for req, res in zip(messages[::2], messages[1::2], strict=True):
        method = METHODS[req["method"]]
        methods.add(req["method"])
        for message, suffix in [(req, "Request"), (res, "ResultResponse")]:
            spec = {**schema, "$ref": f"#/$defs/{method}{suffix}"}
            Draft202012Validator(spec).validate(message)
    if methods != set(METHODS):
        raise ValueError("missing protocol coverage")
    print(f"Validated {len(messages)} MCP messages against the 2026-07-28 schema")


if __name__ == "__main__":
    main()
