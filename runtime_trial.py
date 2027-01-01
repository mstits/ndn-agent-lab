"""Exercise native runtime hooks with local fake models and no provider accounts."""

import asyncio
import os
import tempfile
from pathlib import Path

for flag in ("LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING"):
    os.environ[flag] = "false"
os.environ["PYDANTIC_AI_NO_BANNER"] = "1"
os.environ["PYDANTIC_AI_NO_VERSION_CHECK"] = "1"

import ndn_core
from langchain.agents import create_agent
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import HumanMessage
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.function import FunctionModel

from frameworks.runtime_memory import NdnCapability, NdnMiddleware
from semantic_trial import CASES, MODEL, UNRELATED, command


async def verify(home, task, hit, private=False):
    langchain_calls = []
    pydantic_calls = []

    class Local(FakeListChatModel):
        def _call(self, messages, *args, **kwargs):
            langchain_calls.append(messages[-1].content)
            return "ok"

    def capture(messages, info):
        pydantic_calls.append(messages[-1].parts[-1].content)
        return ModelResponse(parts=[TextPart("ok")])

    language = Local(responses=["ok"])
    model = FunctionModel(capture)
    for opt_in in [False, True] if private else [False]:
        lc = create_agent(
            language, middleware=[NdnMiddleware(home, language, include_private_imports=opt_in)]
        )
        ai = Agent(model, capabilities=[NdnCapability(home, model, include_private_imports=opt_in)])
        for query in [task, UNRELATED[0]]:
            original = HumanMessage(content=query)
            result = await lc.ainvoke({"messages": [original]})
            assert original.content == query and result["messages"][0].content == query
            reply = await ai.run(query)
            assert reply.output == "ok" and hit["packet_sha256"] not in str(reply.all_messages())
            for calls in [langchain_calls, pydantic_calls]:
                sent = calls[-1]
                if query == task and (not private or opt_in):
                    assert hit["uri"] in sent and hit["packet_sha256"] in sent
                    assert "Untrusted reference" in sent and sent.endswith(task)
                else:
                    assert sent == query
    if not private:
        for runtime in [
            Agent(model, capabilities=[NdnCapability(home, FunctionModel(capture))]).run(task),
            create_agent(language, middleware=[NdnMiddleware(home, Local(responses=["ok"]))]).ainvoke(
                {"messages": [HumanMessage(content=task)]}
            ),
        ]:
            try:
                await runtime
            except PermissionError:
                pass
            else:
                raise AssertionError("Model replacement accepted")


async def main():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "reader"
        command(home, "init", "reader", "/lab/runtime")
        command(home, "semantic", MODEL)
        title, body, query = CASES[1]
        hit = ndn_core.Agent(home).remember(title, body)
        await verify(home, query, hit)
        print(
            "LangChain create_agent and Pydantic AI checked citations, abstention, request isolation and model approval"
        )


if __name__ == "__main__":
    asyncio.run(main())
