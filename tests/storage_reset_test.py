import asyncio

import numpy as np
from lightrag import LightRAG
from lightrag.utils import EmbeddingFunc

from backend.core.ids import safe_document_key
from backend.rag import storage


def test_reprocessing_keeps_lightrag_configuration_identity(tmp_path, monkeypatch):
    document_id = "reprocess.pdf"
    workspace = safe_document_key(document_id)
    root = tmp_path / "documents"
    document_dir = root / workspace
    monkeypatch.setattr(storage, "RAG_STORAGE_DIR", tmp_path)
    monkeypatch.setattr(storage, "document_storage_dir", lambda _: document_dir)

    async def embed(texts):
        return np.zeros((len(texts), 8))

    async def llm(*args, **kwargs):
        raise AssertionError("Storage initialization must not call an LLM")

    def new_rag():
        return LightRAG(
            working_dir=str(root), workspace=workspace, llm_model_func=llm,
            embedding_func=EmbeddingFunc(embedding_dim=8, max_token_size=512, func=embed),
        )

    async def run():
        first = new_rag()
        await first.initialize_storages()
        await first.finalize_storages()
        stale = document_dir / "stale-index.json"
        stale.write_text("{}")
        storage.ensure_document_storage_reset(document_id)
        assert not stale.exists()
        second = new_rag()
        try:
            await second.initialize_storages()
        finally:
            await second.finalize_storages()

    asyncio.run(run())
