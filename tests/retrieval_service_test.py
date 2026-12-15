from pathlib import Path

import pytest
from fastapi.responses import JSONResponse
from backend.core.models import StorageReadiness
from backend.schemas import ChatRequest
from backend.services import retrieval_service as retrieval


@pytest.mark.parametrize("mode", ["hybrid", "local", "global"])
def test_multimodal_preserves_requested_mode_and_rerank(mode):
    request = ChatRequest(question="图形是什么？", mode=mode)
    assert retrieval.effective_query_mode_for_chat(request) == mode
    assert retrieval.effective_rerank_for_chat(request, True)
    assert not retrieval.effective_rerank_for_chat(request, False)


def test_text_retrieval_respects_explicit_settings(monkeypatch):
    request = ChatRequest(question="概念解释", vlm_enhanced=False)
    monkeypatch.setenv("CHAT_FAST_TEXT_QUERY_MODE", "naive")
    monkeypatch.setenv("CHAT_FAST_TEXT_ENABLE_RERANK", "true")
    assert retrieval.effective_query_mode_for_chat(request) == "naive"
    assert retrieval.effective_rerank_for_chat(request, True)
    assert retrieval.query_kwargs_for_chat(request, False)["chunk_top_k"] == 8


def test_document_ids_are_deduplicated_in_requested_order():
    request = ChatRequest(question="比较", document_ids=["b.pdf", "a.pdf", "b.pdf"])
    assert retrieval.normalize_chat_document_ids(request) == ["b.pdf", "a.pdf"]


@pytest.mark.parametrize("processing,ready", [(True, True), (False, False), (False, True)])
def test_readiness_checks_processing_and_index(monkeypatch, tmp_path, processing, ready):
    monkeypatch.setattr(retrieval, "document_path", lambda id: tmp_path/id)
    monkeypatch.setattr(retrieval, "document_storage_dir", lambda id: tmp_path/id)
    monkeypatch.setattr(retrieval, "document_status", lambda _: "ready_for_chat" if ready else "uploaded")
    monkeypatch.setattr(retrieval, "is_document_processing", lambda _: processing)
    monkeypatch.setattr(retrieval, "document_storage_readiness", lambda _: StorageReadiness(ready=ready,status="ready_for_chat" if ready else "uploaded",warnings=[],storage_dir=Path(tmp_path)))
    result = retrieval.validate_chat_document_contexts(["a.pdf"])
    if processing or not ready:
        assert isinstance(result,JSONResponse)
        assert result.status_code == 409
    else:
        assert result[0].document_id == "a.pdf"
