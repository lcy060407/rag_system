import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest

from backend.rag import factory
from backend.api import health


@pytest.mark.parametrize("raw_messages", [False, True])
def test_local_vision_preserves_pixels_and_system_instructions(monkeypatch, raw_messages):
    monkeypatch.setenv("LLM_BINDING_API_KEY", "local-no-auth")
    monkeypatch.setenv("QWEN_API_KEY", "local-no-auth")
    monkeypatch.setenv("QWEN_VL_MODEL", "/model")
    monkeypatch.setenv("QWEN_BASE_URL", "http://127.0.0.1:30000/v1")
    monkeypatch.setenv("LLM_ENABLE_THINKING", "false")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "900")
    client = AsyncMock()
    client.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content='{"shape":"circle"}'))]
    )
    def make_client(**kwargs):
        assert kwargs["base_url"] == "http://127.0.0.1:30000/v1"
        return client
    monkeypatch.setattr(factory, "AsyncOpenAI", make_client)
    _, vision = factory.build_model_functions()
    kwargs = {"image_data": "pixel-data"}
    if raw_messages:
        kwargs = {"messages": [{"role": "user", "content": [
            {"type": "text", "text": "Describe"},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,pixel-data"}},
        ]}]}
    assert asyncio.run(vision("Describe", system_prompt="Return JSON only", max_tokens=100, **kwargs))
    sent = client.chat.completions.create.call_args.kwargs
    assert sent["model"] == "/model"
    assert sent["messages"][0] == {"role": "system", "content": "Return JSON only"}
    assert sent["messages"][1]["content"][1]["image_url"]["url"].endswith("pixel-data")
    assert sent["timeout"] == 900
    assert sent["max_tokens"] == 100
    assert sent["extra_body"]["chat_template_kwargs"]["enable_thinking"] is False
    client.close.assert_awaited_once()


def test_local_model_keeps_history_and_merges_template_options(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "/model")
    monkeypatch.setenv("LLM_BINDING_HOST", "http://127.0.0.1:30000/v1")
    monkeypatch.setenv("LLM_BINDING_API_KEY", "local-no-auth")
    monkeypatch.setenv("LLM_ENABLE_THINKING", "false")
    monkeypatch.setenv("LLM_MAX_TOKENS", "4096")
    complete = AsyncMock(return_value="answer")
    monkeypatch.setattr(factory, "openai_complete_if_cache", complete)
    llm, _ = factory.build_model_functions()
    history = [{"role": "user", "content": "earlier question"}]
    answer = asyncio.run(llm("question", history_messages=history, max_tokens=100,
        extra_body={"chat_template_kwargs": {"other_option": True}}))
    assert answer == "answer"
    call = complete.call_args
    assert call.args[0] == "/model"
    assert call.kwargs["base_url"] == "http://127.0.0.1:30000/v1"
    assert call.kwargs["history_messages"] == history
    assert call.kwargs["max_tokens"] == 100
    assert call.kwargs["extra_body"]["chat_template_kwargs"] == {
        "other_option": True, "enable_thinking": False,
    }


def test_readiness_rejects_a_missing_model(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "/model")
    monkeypatch.setenv("LLM_BINDING_API_KEY", "local-no-auth")
    client = AsyncMock()
    client.__aenter__.return_value = client
    client.models.list.return_value = SimpleNamespace(data=[SimpleNamespace(id="other")])
    monkeypatch.setattr(health, "AsyncOpenAI", lambda **kwargs: client)
    result = asyncio.run(health.model_ready())
    assert result.status_code == 503
    assert b"model_not_served" in result.body


def test_readiness_rejects_unreachable_service(monkeypatch):
    monkeypatch.setenv("LLM_BINDING_API_KEY", "local-no-auth")
    client = AsyncMock()
    client.__aenter__.return_value = client
    client.models.list.side_effect = ConnectionError("offline")
    monkeypatch.setattr(health, "AsyncOpenAI", lambda **kwargs: client)
    result = asyncio.run(health.model_ready())
    assert result.status_code == 503
    assert b"model_unavailable" in result.body


def test_stream_adapter_yields_deltas_and_reports_truncation(monkeypatch):
    seen=[]
    class Stream:
        async def __aenter__(self): return self
        async def __aexit__(self,*_): pass
        def __aiter__(self): return self.tokens()
        async def tokens(self):
            for text,reason in [("首段",None),("末段","length")]:
                yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=text),finish_reason=reason)])
    class Client:
        def __init__(self,**kwargs):
            assert kwargs["max_retries"]==0
            self.chat=SimpleNamespace(completions=SimpleNamespace(create=self.create))
        async def __aenter__(self): return self
        async def __aexit__(self,*_): pass
        async def create(self,**kwargs):
            seen.append(kwargs)
            assert kwargs["stream"] is True
            return Stream()
    monkeypatch.setattr(factory,"AsyncOpenAI",Client)
    monkeypatch.setenv("LLM_BINDING_API_KEY","test")
    monkeypatch.setenv("LLM_MODEL","/model")
    async def scenario():
        stream=factory.stream_chat_completion([{"role":"user","content":"test"}])
        assert await anext(stream)=="首段"
        assert await anext(stream)=="末段"
        with pytest.raises(RuntimeError,match="未完整结束"):
            await anext(stream)
    asyncio.run(scenario())
    assert len(seen)==1


def test_explicit_json_output_mode_reaches_local_model(monkeypatch):
    monkeypatch.setenv("LLM_BINDING_API_KEY", "local-test")
    complete = AsyncMock(return_value='{"questions":[]}')
    monkeypatch.setattr(factory, "openai_complete_if_cache", complete)
    llm, _ = factory.build_model_functions()
    asyncio.run(llm("Generate JSON", response_format={"type": "json_object"}))
    assert complete.call_args.kwargs["response_format"] == {"type": "json_object"}
