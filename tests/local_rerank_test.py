import asyncio
import threading
from unittest.mock import AsyncMock, Mock

import pytest

from backend.rag import rerank
from backend.api import chat as chat_api
from backend.schemas import ChatRequest, ChatJobCreate


def test_local_rerank_sorts_scores_and_preserves_original_indices(monkeypatch):
    class Encoder:
        def predict(self, pairs, **kwargs):
            assert pairs == [("question", "irrelevant"), ("question", "answer"), ("question", "partial")]
            return [0.02, 0.97, 0.4]

    monkeypatch.setenv("ENABLE_RERANK", "true")
    monkeypatch.setenv("RERANK_BINDING", "local")
    monkeypatch.setenv("RERANK_MODEL", "/local/reranker")
    monkeypatch.setenv("RERANK_TOP_N", "3")
    monkeypatch.delenv("RERANK_BINDING_API_KEY", raising=False)
    monkeypatch.setattr(rerank, "_rerank_runtime_state", {})
    monkeypatch.setattr(rerank, "_configured_local_reranker", lambda _: (Encoder(), threading.Lock()))
    rank = rerank.build_rerank_model_func()
    result = asyncio.run(rank("question", ["irrelevant", "answer", "partial"], top_n=2))
    assert result == [{"index": 1, "relevance_score": .97}, {"index": 2, "relevance_score": .4}]
    assert rerank.current_rerank_runtime_status()["successful_calls"] == 1
    assert asyncio.run(rank("question", [])) == []


def test_local_reranker_load_failure_is_not_reported_as_enabled(monkeypatch):
    monkeypatch.setenv("ENABLE_RERANK", "true")
    monkeypatch.setenv("RERANK_BINDING", "local")
    monkeypatch.setenv("RERANK_MODEL", "/missing/model")
    monkeypatch.setattr(rerank, "_rerank_runtime_state", {})
    def missing(_):
        raise FileNotFoundError("missing model")
    monkeypatch.setattr(rerank, "_configured_local_reranker", missing)
    assert rerank.build_rerank_model_func() is None
    assert not rerank.current_rerank_runtime_status()["enabled"]


@pytest.mark.parametrize("requested", [False, "auto", True])
def test_deployment_forces_multimodal_for_every_chat(monkeypatch, requested):
    monkeypatch.setenv("CHAT_FORCE_MULTIMODAL", "true")
    service = Mock(return_value={"status":"completed", "result":{"answer":"answer","sources":[]}})
    monkeypatch.setattr(chat_api.jobs, "submit", service)
    request = ChatRequest(question="question", vlm_enhanced=requested)
    assert asyncio.run(chat_api.chat(request)).answer == "answer"
    assert service.call_args.args[0].vlm_enhanced is True
    assert request.vlm_enhanced == requested
    job = ChatJobCreate(**request.model_dump(exclude={"conversation_id"}), request_id="test", conversation_id="test")
    asyncio.run(chat_api.create_request(job))
    assert service.call_args.args[0].vlm_enhanced is True
    assert job.vlm_enhanced == requested
