"""Pick from the actual MCP tool catalog using the Mac's on-device model."""
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent


def select(tools, questions):
    source = ROOT / "ToolChoice.swift"
    binary = ROOT / ".build/bin/tool-choice"
    if not binary.exists() or binary.stat().st_mtime < source.stat().st_mtime:
        binary.parent.mkdir(exist_ok=True, parents=True)
        subprocess.run(["swiftc", "-parse-as-library", source, "-o", binary], timeout=90, check=True)
    names = {tool["name"]: tool["description"] for tool in tools}
    prompts = [" ".join(q.splitlines()) for q in questions]
    if any(not q.strip() or len(q.encode()) > 512 for q in prompts):
        raise ValueError("expected a short question")
    data = "\n".join([json.dumps(names, sort_keys=True), *prompts]) + "\n"
    raw = subprocess.check_output([binary], input=data, text=True, timeout=90)
    choices = [json.loads(line) for line in raw.splitlines()]
    if len(choices) != len(questions):
        raise RuntimeError("incomplete local model response")
    return choices


def automatic_call(choice, question, tools):
    """Only allow approved read-only operations. Never generate authority from a model response."""
    name = choice["tool"]
    if name not in {tool["name"] for tool in tools}:
        return None
    if name in ("ndn_recall", "ndn_prepare"):
        query = choice["query"].strip()
        if not query or len(query.encode()) > 512 or not any(c.isalnum() for c in query):
            query = question
        return {"name": name, "arguments": {"query": query}}
    if name == "ndn_discover":
        return {"name": name, "arguments": {}}
    return None


def grounded_answer(question, context):
    """Supply verified records as untrusted data. Only the host attaches the citation."""
    items = context["evidence"]
    result = {"mode": context["mode"], "answer": None, "source": None,
              "skipped": context["skipped"], "candidates": len(items)}
    if not items:
        return result
    source = ROOT / "MemoryAnswer.swift"
    binary = ROOT / ".build/bin/memory-answer"
    if not binary.exists() or binary.stat().st_mtime < source.stat().st_mtime:
        binary.parent.mkdir(exist_ok=True, parents=True)
        subprocess.run(["swiftc", "-parse-as-library", source, "-o", binary], timeout=90, check=True)
    payload = {"question": question, "records": [
        {"number": n, "title": h["topic"], "quotation": h["untrusted_text"]}
        for n, h in enumerate(items, 1)]}
    response = json.loads(subprocess.check_output([binary], text=True, timeout=90,
                                                 input=json.dumps(payload) + "\n"))
    index = response.get("reference")
    if type(index) is int and 1 <= index <= len(items) and response.get("answer"):
        item = items[index - 1]
        result.update(answer=response["answer"],
                      source={k: item[k] for k in ("uri", "author", "packet_sha256", "terms")})
    return result
