"""Verify the configured local model returns usable text and JSON."""
import asyncio
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.config import load_runtime_config
from backend.rag.factory import build_model_functions


async def main():
    load_runtime_config()
    llm, _ = build_model_functions()
    text = await llm("请仅回复：本地模型连接成功", max_tokens=100)
    assert "本地模型连接成功" in text, text
    raw = await llm(
        '只输出合法 JSON：{"ok":true,"value":42}',
        system_prompt="严格遵循指定格式，只输出 JSON，不要代码块。",
        temperature=0,
        max_tokens=100,
    )
    assert json.loads(raw) == {"ok": True, "value": 42}, raw
    print(json.dumps({"ok": True, "model": os.getenv("LLM_MODEL"), "text": text, "json": json.loads(raw)}, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
