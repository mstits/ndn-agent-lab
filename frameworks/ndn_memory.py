"""LangChain adapter using the native Rust profile. Evidence is untrusted data."""
from pathlib import Path

import ndn_core
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from langchain_core.runnables import RunnableParallel, RunnablePassthrough


class NdnRetriever(BaseRetriever):
    """One approved profile per trust boundary. The host controls all downstream consumers."""
    profile: Path
    include_private_imports: bool = False

    def _get_relevant_documents(self, query, *, run_manager):
        result = ndn_core.Agent(self.profile).prepare(query)
        docs = []
        for item in result["evidence"]:
            if item["terms"] == "private-recipient" and not self.include_private_imports:
                continue
            metadata = {k: v for k, v in item.items() if k != "untrusted_text"}
            metadata.update(source=item["uri"], score=result["scores"][item["id"]], untrusted=True)
            docs.append(Document(id=item["id"], page_content=item["untrusted_text"], metadata=metadata))
        return docs


def with_memory(profile, downstream, *, include_private_imports=False):
    """Run local retrieval before every call. Pass the task and evidence in separate fields."""
    return RunnableParallel(
        task=RunnablePassthrough(),
        evidence=NdnRetriever(profile=profile, include_private_imports=include_private_imports),
    ) | downstream
