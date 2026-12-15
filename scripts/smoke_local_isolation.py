"""Verify a novel PDF fact is retrieved only from its selected document."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import uuid

import httpx
from reportlab.pdfgen import canvas


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reference-report", type=Path, default=Path("test-results/local-rag-e2e.json"))
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    reference = json.loads(args.reference_report.read_text())
    assert reference["ok"], "First document must have passed the full RAG check"
    output = args.reference_report.parent
    code = "LANTERN-" + uuid.uuid4().hex[:8].upper()
    pdf = output / "isolation-fixture.pdf"
    page = canvas.Canvas(str(pdf))
    page.setFont("Helvetica", 14)
    for index, line in enumerate([
        "Local RAG verification laboratory",
        f"The laboratory calibration code is {code}.",
        "The laboratory opens every Tuesday at 14:20.",
        "This document is the authoritative record of the calibration code.",
    ]):
        page.drawString(50, 780 - index * 30, line)
    page.save()
    fixture_report = output / "local-rag-fixture.json"
    subprocess.run([
        sys.executable, str(Path(__file__).with_name("smoke_local_rag_e2e.py")),
        str(pdf), "--base-url", args.base_url,
        "--question", "What is the laboratory calibration code stated in this document?",
        "--expect", code, "--report", str(fixture_report),
    ], check=True)
    fixture = json.loads(fixture_report.read_text())
    with httpx.Client(base_url=args.base_url, timeout=1800) as client:
        response = client.post("/api/chat", json={
            "document_id": reference["document_id"],
            "question": "这份傅里叶变换文档有没有提供实验室校验代号？没有的话请明确说明，不要推测。",
            "mode": "hybrid", "vlm_enhanced": False,
            "use_profile": False, "use_memory": False,
        })
        response.raise_for_status()
        chat = response.json()
    assert code not in chat["answer"], "Fact leaked from another document"
    assert all(s["document_id"] == reference["document_id"] for s in chat["sources"])
    assert any(word in chat["answer"] for word in ("没有", "未提供", "未提及", "未包含", "不包含")), chat["answer"]
    result = {"ok": True, "code": code, "reference_document": reference["document_id"],
              "fixture_document": fixture["document_id"], "unanswerable_query": chat}
    (output / "local-rag-isolation.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
