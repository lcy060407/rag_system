"""Verify real local relevance scoring, ordering and LightRAG result format."""
import asyncio
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.config import load_runtime_config
from backend.rag.rerank import build_rerank_model_func, current_rerank_runtime_status


async def main():
    load_runtime_config()
    rank = build_rerank_model_func()
    assert rank is not None, current_rerank_runtime_status()
    started = time.monotonic()
    result = await rank("法国的首都是哪里？", [
        "香蕉是一种热带水果。", "法国的首都是巴黎。", "柏林是德国的首都。",
    ], top_n=3)
    assert result[0]["index"] == 1, result
    assert all(0 <= item["relevance_score"] <= 1 for item in result), result
    assert result[0]["relevance_score"] > result[-1]["relevance_score"], result
    report = {"ok": True, "results": result, "seconds": round(time.monotonic()-started, 2),
              "runtime": current_rerank_runtime_status()}
    Path("test-results").mkdir(exist_ok=True)
    Path("test-results/local-rerank.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
