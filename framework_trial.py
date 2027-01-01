"""Offline framework tests with a temporary encrypted profile and synthetic notes."""

import asyncio
import json
import sqlite3
import subprocess
import tempfile
from pathlib import Path

import ndn_core
from langchain_core.runnables import RunnableLambda

from frameworks.ndn_memory import NdnRetriever, memory_graph, with_memory
from semantic_trial import CASES, CLI, MODEL, UNRELATED, command


async def trial():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "agent"
        command(home, "init", "reader", "/lab/adapters")
        command(home, "semantic", MODEL)
        title, text, task = CASES[1]
        command(home, "init-index")
        agent = ndn_core.Agent(home)
        entry = {"topic": title, "text": text}
        assert agent.archive([entry, entry]) == 1
        (note,) = agent.prepare(task)["evidence"]
        assert agent.remember(title, text) == note
        assert agent.index_stats()["records"] == 1
        assert not agent.recall("")["memories"]
        try:
            agent.archive([{"topic": "Test", "text": "valid"}, {"topic": "", "text": "invalid"}])
        except ValueError:
            pass
        else:
            raise AssertionError("invalid batch accepted")
        assert agent.index_stats()["records"] == 1
        reader = NdnRetriever(profile=home)
        (doc,) = reader.invoke(task)
        assert doc.page_content == text and doc.metadata["untrusted"]
        assert doc.metadata["source"] == note["uri"]
        assert doc.metadata["packet_sha256"] == note["packet_sha256"]
        pipeline = with_memory(home, RunnableLambda(lambda row: row))
        assert await pipeline.ainvoke(task) == {"task": task, "evidence": [doc]}
        assert pipeline.invoke(UNRELATED[1])["evidence"] == []
        print("LangChain Python synchronous and asynchronous retrieval passed", flush=True)
        graph = memory_graph(
            home, lambda state: {"answer": [d.metadata["source"] for d in state["evidence"]]}
        )
        assert graph.invoke({"task": task}) == {"answer": [note["uri"]]}
        assert await graph.ainvoke({"task": UNRELATED[1], "evidence": [doc]}) == {"answer": []}
        print("LangGraph automatic retrieval and per-request isolation passed")
        await asyncio.to_thread(
            subprocess.run,
            ["node", "frameworks/check.mjs", home, task, note["uri"], note["packet_sha256"]],
            check=True,
        )

        assert agent.index_stats()["records"] == 2
        # Read the archived signed citation via a fresh process and the MCP resources API.
        from agent_trial import client

        async with client(home, []) as c:
            read = await c.request("resources/read", uri=note["uri"])
            assert json.loads(read["result"]["contents"][0]["text"]) == note
            assert (await c.call("ndn_prepare", query=task))["evidence"][0] == note
        raw = (home / "archive.sqlite3").read_bytes()
        for marker in (title, text, note["id"], note["packet_sha256"]):
            assert marker.encode() not in raw
        await asyncio.to_thread(subprocess.run, [CLI, "forget", home, note["id"]], check=True)
        assert agent.index_stats()["records"] == 1
        assert not agent.prepare(task)["evidence"]
        with sqlite3.connect(home / "archive.sqlite3") as db:
            db.execute("UPDATE pages SET data=zeroblob(length(data))")
        db.close()
        try:
            agent.prepare(task)
        except ValueError as error:
            assert "authentication failed" in str(error)
        else:
            raise AssertionError("corrupt vectors accepted")
        print("Encrypted archive, atomic batch, duplicate, MCP, deletion and corruption checks passed")

        overflow = Path(tmp) / "overflow"
        command(overflow, "init", "overflow", "/lab/adapters")
        writer = ndn_core.Agent(overflow)
        for n in range(256):
            writer.remember("Hourly log", f"Station {n}")
        command(overflow, "semantic", MODEL)
        command(overflow, "init-index")
        extra = writer.remember(title, text)
        assert writer.index_stats()["records"] == 1
        assert writer.read(extra["id"]) == extra
        assert writer.prepare(task)["evidence"][0] == extra
        print("Normal save and retrieval beyond the 256-entry active vault passed")


if __name__ == "__main__":
    asyncio.run(trial())
