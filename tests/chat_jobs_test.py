import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from backend.schemas import ChatJobCreate, ChatRequest, ChatResponse, ConversationImportItem, ConversationMessageImport, SourceItem
from backend.storage import sqlite
from backend.services import chat_job_service as jobs, conversation_service as conversations, answer_service as answers


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(sqlite, "APP_DATA_DIR", tmp_path)
    monkeypatch.setattr(sqlite, "METADATA_DB_PATH", tmp_path / "metadata.sqlite3")
    monkeypatch.setattr(jobs, "refresh_memory_candidates", lambda _: None)
    return tmp_path


def payload(**changes):
    return ChatJobCreate(**dict({"request_id":"request1", "conversation_id":"conversation1", "client_user_message_id":"user1", "question":"说明图形", "document_ids":["a.pdf"]}, **changes))


def test_duplicate_request_disconnect_partial_and_final_restore(isolated, monkeypatch):
    async def scenario():
        release = asyncio.Event()
        first_delta = asyncio.Event()
        calls = []
        async def generate(request, progress):
            calls.append(request)
            await progress(stage="retrieving")
            await progress(stage="generating", evidence=[], sources=[], images=[])
            await progress(delta="第一段")
            # Force a durable flush while generation is still held open.
            await progress(stage="generating")
            first_delta.set()
            await release.wait()
            await progress(delta="。第二段。")
            return ChatResponse(answer="第一段。第二段。", sources=[])
        monkeypatch.setattr(jobs, "generate_answer", generate)
        accepted = jobs.submit(payload())
        assert accepted["status"] == "running"
        await first_delta.wait()
        recovered = jobs.public_job(jobs.get_job(accepted["id"]))
        assert recovered["answer"] == "第一段"
        assert recovered["stage"] == "generating"
        assert jobs.submit(payload())["id"] == accepted["id"]
        release.set()
        await asyncio.gather(*list(jobs._tasks.values()))
        done = jobs.list_jobs("conversation1")[0]
        assert done["status"] == "completed"
        assert done["answer"] == "第一段。第二段。"
        assert len(calls) == 1
        assert jobs.submit(payload())["answer"] == done["answer"]
        assert len(conversations.list_messages("conversation1")) == 2
        with pytest.raises(HTTPException) as exc:
            jobs.submit(payload(question="不同问题"))
        assert exc.value.status_code == 409
    asyncio.run(scenario())


def test_failure_preserves_partial_and_never_restarts(isolated, monkeypatch):
    async def scenario():
        async def generate(request, progress):
            await progress(delta="已产生的正文")
            raise RuntimeError("connection lost")
        monkeypatch.setattr(jobs, "generate_answer", generate)
        jobs.submit(payload())
        await asyncio.gather(*list(jobs._tasks.values()))
        failed = jobs.submit(payload())
        assert failed["status"] == "failed"
        assert failed["answer"] == "已产生的正文"
        assert failed["error"] == "connection lost"
        assert not jobs._tasks
    asyncio.run(scenario())


def test_restart_recovers_committed_answer_and_marks_unfinished(isolated, monkeypatch):
    async def scenario():
        async def generate(request, progress):
            await asyncio.Event().wait()
        monkeypatch.setattr(jobs, "generate_answer", generate)
        jobs.submit(payload())
        await asyncio.sleep(0)
        await jobs.shutdown_jobs()
        with sqlite.metadata_connection() as db:
            db.execute("UPDATE chat_requests SET status='running',stage='generating',answer='partial'")
        jobs.recover_interrupted_jobs()
        assert jobs.get_job("request1")["status"] == "failed"
        assert jobs.get_job("request1")["answer"] == "partial"
        conversations.append_message(conversation_id="conversation1", message_id="assistant_request1", role="assistant", content="完成但未确认的答案", document_ids=["a.pdf"])
        with sqlite.metadata_connection() as db:
            db.execute("UPDATE chat_requests SET status='running'")
        jobs.recover_interrupted_jobs()
        assert jobs.get_job("request1")["status"] == "completed"
        assert json.loads(jobs.get_job("request1")["response_json"])["answer"] == "完成但未确认的答案"
    asyncio.run(scenario())


def test_old_import_does_not_overwrite_server_answer(isolated):
    conversations.ensure_conversation_for_chat(conversation_id="conversation1", question="问题", document_ids=["a.pdf"], level="expert", mode="hybrid")
    conversations.append_message(conversation_id="conversation1", message_id="m1", role="assistant", content="后台完整答案", document_ids=["a.pdf"])
    conversations.upsert_imported_conversation(ConversationImportItem(id="conversation1",title="旧标题",messages=[]))
    conversations.upsert_imported_message("conversation1", ConversationMessageImport(id="m1",role="assistant",content="本地旧答案"))
    assert conversations.list_messages("conversation1")[0].content == "后台完整答案"
    assert conversations.read_conversation("conversation1").level == "expert"


def test_clear_during_generation_does_not_resurrect_messages(isolated, monkeypatch):
    async def scenario():
        async def generate(request, progress):
            await progress(delta="partial")
            await asyncio.Event().wait()
        monkeypatch.setattr(jobs, "generate_answer", generate)
        jobs.submit(payload())
        await asyncio.sleep(0)
        await jobs.cancel_conversation_jobs("conversation1")
        conversations.clear_messages("conversation1")
        assert jobs.list_jobs("conversation1") == []
        assert conversations.list_messages("conversation1") == []
    asyncio.run(scenario())


@pytest.mark.parametrize("document_count,with_images", [(1, False), (1, True), (3, True)])
def test_one_retrieval_per_document_one_generation_same_citations(monkeypatch, tmp_path, document_count, with_images):
    from backend.core.models import ImageAsset
    ids = [f"doc{i}.pdf" for i in range(document_count)]
    contexts = [SimpleNamespace(document_id=id, name=id, status="ready_for_chat") for id in ids]
    monkeypatch.setattr(answers, "validate_chat_document_contexts", lambda docs: [c for c in contexts if c.document_id in docs])
    monkeypatch.setattr(answers, "compile_personalization", lambda **_: SimpleNamespace(generation_prompt="个性化",retrieval_hints=[]))
    monkeypatch.setattr(answers, "document_lock", AsyncMock(side_effect=lambda _: asyncio.Lock()))
    monkeypatch.setattr(answers, "build_rerank_query_config", lambda _: {"enabled":True})
    retrieval_calls = []
    async def get_rag(id):
        async def retrieve(query, params):
            retrieval_calls.append((id, params.enable_rerank))
            return {"data":{"chunks":[{"chunk_id":"ranked", "content":f"{id}独有证据", "rerank_score":0.91}],"entities":[],"relationships":[]}}
        return SimpleNamespace(_ensure_lightrag_initialized=AsyncMock(return_value={"success":True}), lightrag=SimpleNamespace(aquery_data=retrieve))
    monkeypatch.setattr(answers, "get_rag", get_rag)
    monkeypatch.setattr(answers, "map_retrieved_chunks_to_sources", lambda id,name,chunks,limit: [SourceItem(id=id+":ranked", document_id=id, document_name=name, text=chunks[0]["content"], page=2, content_index=7, rank=1, score=chunks[0]["rerank_score"], score_type="rerank")])
    img = tmp_path / "image.png"; img.write_bytes(b"test-image")
    monkeypatch.setattr(answers, "get_document_images", lambda id: [ImageAsset(image_id="image"+id,document_id=id,document_name=id,filename="image.png",caption="图",footnote=None,page=2,bbox=None,absolute_path=img,url="/image.png",content_index=7,context_text="图")] if with_images else [])
    monkeypatch.setattr(answers, "image_file_exists", lambda _: True)
    generation_calls = []
    async def stream(messages, vision=False):
        generation_calls.append((messages,vision))
        yield "第一段"
        yield "第二段"
    monkeypatch.setattr(answers, "stream_chat_completion", stream)
    progress = []
    async def emit(**event): progress.append(event)
    result = asyncio.run(answers.generate_answer(ChatRequest(question="请总结并比较图形",document_ids=ids),emit))
    assert retrieval_calls == [(id,True) for id in ids]
    assert len(generation_calls) == 1
    assert generation_calls[0][1] is with_images
    sent = str(generation_calls[0][0])
    assert all(source.id in sent and source.text in sent for source in result.sources)
    assert [s.score for s in result.sources] == [0.91]*document_count
    assert result.answer == "第一段第二段"
    assert [p["stage"] for p in progress if "stage" in p] == ["reading","retrieving","generating"]
    assert [p["delta"] for p in progress if "delta" in p] == ["第一段","第二段"]
    assert len(result.related_images) == (document_count if with_images else 0)


def test_sse_disconnect_does_not_cancel_job_and_reconnect_gets_final(isolated, monkeypatch):
    from backend.api.chat import request_events
    async def scenario():
        release = asyncio.Event()
        async def generate(request, progress):
            await release.wait()
            return ChatResponse(answer="断线后完成",sources=[])
        monkeypatch.setattr(jobs,"generate_answer",generate)
        jobs.submit(payload())
        response = await request_events("request1")
        stream = response.body_iterator
        first = await anext(stream)
        assert '"status": "running"' in first
        await stream.aclose()
        assert not jobs._tasks["request1"].cancelled()
        release.set()
        await asyncio.gather(*list(jobs._tasks.values()))
        reconnected = await request_events("request1")
        event = await anext(reconnected.body_iterator)
        assert '"status": "completed"' in event
        assert "断线后完成" in event
        await reconnected.body_iterator.aclose()
    asyncio.run(scenario())


def test_job_validation_failure_is_durable_and_keeps_http_status(isolated, monkeypatch):
    async def scenario():
        async def generate(request, progress):
            raise HTTPException(409,{"error":"knowledge_base_not_ready","message":"请先解析文档"})
        monkeypatch.setattr(jobs,"generate_answer",generate)
        jobs.submit(payload())
        await asyncio.gather(*list(jobs._tasks.values()))
        job=jobs.public_job(jobs.get_job("request1"))
        assert job["error_status"] == 409
        assert job["status"] == "failed"
        assert job["error"] == "请先解析文档"
    asyncio.run(scenario())
