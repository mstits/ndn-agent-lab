"""Offline framework tests with a temporary encrypted profile and synthetic notes."""
import asyncio
from pathlib import Path
import subprocess
import tempfile

import ndn_core
from langchain_core.runnables import RunnableLambda

from frameworks.ndn_memory import NdnRetriever, with_memory
from semantic_trial import command, CASES, MODEL, UNRELATED


async def trial():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "agent"
        command(home, "init", "reader", "/lab/adapters")
        command(home, "semantic", MODEL)
        title, text, task = CASES[1]
        note = ndn_core.Agent(home).remember(title, text)
        reader = NdnRetriever(profile=home)
        doc, = reader.invoke(task)
        assert doc.page_content == text and doc.metadata["untrusted"]
        assert doc.metadata["source"] == note["uri"]
        assert doc.metadata["packet_sha256"] == note["packet_sha256"]
        pipeline = with_memory(home, RunnableLambda(lambda row: row))
        assert await pipeline.ainvoke(task) == {"task": task, "evidence": [doc]}
        assert pipeline.invoke(UNRELATED[1])["evidence"] == []
        print("LangChain Python synchronous and asynchronous retrieval passed", flush=True)
        subprocess.run(["node", "frameworks/check.mjs", home, task,
                        note["uri"], note["packet_sha256"]], check=True)


if __name__ == "__main__":
    asyncio.run(trial())
