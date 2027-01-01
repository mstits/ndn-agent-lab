"""Validate the actual Rust client/server wire transcript against the published MCP schema."""
import sys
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


def validate_live(schema, report):
    requests = {}
    kinds = set()
    notifications = {"notifications/subscriptions/acknowledged": "SubscriptionsAcknowledgedNotification",
                     "notifications/resources/updated": "ResourceUpdatedNotification",
                     "notifications/cancelled": "CancelledNotification"}
    methods = {**METHODS, "subscriptions/listen": "SubscriptionsListen"}
    messages = report["mcp"]["messages"]
    for message in messages:
        if "method" in message and "id" in message:
            name = methods[message["method"]]
            requests[message["id"]] = name
            kind = name + "Request"
        elif "method" in message:
            kind = notifications[message["method"]]
        elif "error" in message:
            kind = "JSONRPCErrorResponse"
        else:
            kind = requests[message["id"]] + "ResultResponse"
        kinds.add(kind)
        Draft202012Validator({**schema, "$ref": f"#/$defs/{kind}"}).validate(message)
    required = set(notifications.values()) | {"SubscriptionsListenRequest",
        "SubscriptionsListenResultResponse", "ReadResourceResultResponse", "JSONRPCErrorResponse"}
    if "delegation" in report:
        required = {method + suffix for method in METHODS.values()
                    for suffix in ("Request", "ResultResponse")}
        tools = {tool["name"]: tool for row in messages for tool in row.get("result", {}).get("tools", [])}
        called = set()
        for req, reply in zip(messages[::2], messages[1::2], strict=True):
            if req["method"] != "tools/call":
                continue
            name = req["params"]["name"]
            called.add(name)
            tool = tools[name]
            Draft202012Validator(tool["inputSchema"]).validate(req["params"]["arguments"])
            if not reply["result"].get("isError"):
                Draft202012Validator(tool["outputSchema"]).validate(reply["result"]["structuredContent"])
        if called != set(tools):
            raise ValueError("not all agent tools exercised")
    if not required <= kinds:
        raise ValueError("missing live protocol coverage")
    print(f"Validated {len(messages)} captured MCP messages against 2026-07-28")


def main():
    schema = Path(__file__).parent.joinpath(".build/schema.json").read_bytes()
    if hashlib.sha256(schema).hexdigest() != SCHEMA_SHA256:
        raise ValueError("schema differs from the reviewed 2026-07-28 revision")
    schema = json.loads(schema)
    if len(sys.argv) > 1:
        validate_live(schema, json.loads(Path(sys.argv[1]).read_text()))
        return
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
