import asyncio
import atexit
import json

import numpy as np
from PIL import Image
from lightrag import LightRAG
from lightrag.utils import EmbeddingFunc
from raganything import RAGAnything, RAGAnythingConfig


def test_image_caption_is_extracted_merged_and_persisted(tmp_path):
    async def embed(texts):
        return np.ones((len(texts), 8))

    async def llm(*args, **kwargs):
        return "entity<|#|>RED TRIANGLE<|#|>concept<|#|>The upper shape is a red triangle.\n<|COMPLETE|>"

    async def vision(*args, **kwargs):
        assert kwargs.get("image_data"), "Actual pixels must reach the caption adapter"
        return json.dumps({
            "detailed_description": "The upper shape is a red triangle.",
            "entity_info": {"entity_name": "Geometry panel", "entity_type": "image",
                            "summary": "A red triangle in the geometry panel."},
        })

    async def run():
        root = tmp_path / "storage"
        rag = LightRAG(working_dir=str(root), workspace="visual-test", llm_model_func=llm,
                       entity_extract_max_gleaning=0,
                       embedding_func=EmbeddingFunc(embedding_dim=8, max_token_size=512, func=embed))
        await rag.initialize_storages()
        wrapper = None
        try:
            await rag.ainsert("The fixture has a geometry panel.", ids="doc-fixture", file_paths="fixture.pdf")
            before = await rag.doc_status.get_by_id("doc-fixture")
            wrapper = RAGAnything(lightrag=rag, llm_model_func=llm, vision_model_func=vision,
                                  config=RAGAnythingConfig(working_dir=str(root)))
            # This integration test starts with a parsed image; MinerU runs in the real PDF smoke test.
            wrapper._parser_installation_checked = True
            assert (await wrapper._ensure_lightrag_initialized())["success"]
            picture = tmp_path / "figure.png"
            Image.new("RGB", (32, 32), "red").save(picture)
            await wrapper._process_multimodal_content_individual(
                [{"type": "image", "img_path": str(picture), "page_idx": 0}],
                "fixture.pdf", "doc-fixture",
            )
            after = await rag.doc_status.get_by_id("doc-fixture")
            added = set(after["chunks_list"]) - set(before["chunks_list"])
            assert len(added) == 1, "Image ingestion silently failed instead of linking a chunk"
            chunk = await rag.text_chunks.get_by_id(added.pop())
            assert "red triangle" in chunk["content"]
            assert chunk["full_doc_id"] == "doc-fixture"
            assert await rag.chunk_entity_relation_graph.has_node("Geometry panel (image)")
            await rag._insert_done()
            saved = json.loads((root / "visual-test" / "kv_store_text_chunks.json").read_text())
            assert len(saved) == 2
        finally:
            if wrapper is not None:
                atexit.unregister(wrapper.close)
                await wrapper.finalize_storages()
            else:
                await rag.finalize_storages()

    asyncio.run(run())
