"""Exercise real upload -> MinerU -> indexing -> hybrid chat, without mocks."""
import argparse
import json
from pathlib import Path
import time

import httpx


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--question", required=True)
    parser.add_argument("--expect", action="append", default=[])
    parser.add_argument("--document-id", help="Reprocess an already uploaded test document")
    parser.add_argument("--query-only", action="store_true", help="Verify an existing index, including after restart")
    parser.add_argument("--report", type=Path, default=Path("test-results/local-rag-e2e.json"))
    args = parser.parse_args()
    if args.query_only and not args.document_id:
        parser.error("--query-only requires --document-id")
    report = {"pdf": str(args.pdf), "question": args.question, "ok": False, "query_only": args.query_only, "timings": {}}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    try:
        with httpx.Client(base_url=args.base_url, timeout=3600) as client:
            ready = client.get("/api/ready")
            ready.raise_for_status()
            report["model"] = ready.json()["model"]
            document_id = args.document_id
            if not document_id:
                with args.pdf.open("rb") as file:
                    uploaded = client.post("/api/upload", files={"file": (f"smoke_{time.time_ns()}.pdf", file, "application/pdf")})
                uploaded.raise_for_status()
                document_id = uploaded.json()["document"]["id"]
            report["document_id"] = document_id
            print(f"Test document: {document_id}", flush=True)
            if not args.query_only:
                started = time.monotonic()
                processed = client.post(f"/api/documents/{document_id}/process")
                report["process"] = processed.json()
                processed.raise_for_status()
                report["timings"]["process_seconds"] = round(time.monotonic() - started, 2)
                assert report["process"]["text_indexed"], report["process"]
                assert report["process"]["document"]["status"] == "ready_for_chat", report["process"]
            documents = client.get("/api/documents")
            documents.raise_for_status()
            report["readiness"] = next(d for d in documents.json() if d["id"] == document_id)
            assert report["readiness"]["status"] == "ready_for_chat", report["readiness"]
            print("Indexed; querying hybrid retrieval", flush=True)
            started = time.monotonic()
            response = client.post("/api/chat", json={"document_id": document_id, "question": args.question, "mode": "hybrid", "vlm_enhanced": False, "use_profile": False, "use_memory": False})
            report["chat"] = response.json()
            response.raise_for_status()
            report["timings"]["chat_seconds"] = round(time.monotonic() - started, 2)
            answer = report["chat"]["answer"]
            assert answer.strip(), "Empty answer"
            for expected in args.expect:
                assert expected in answer, f"Answer missing expected fact: {expected}"
            sources = report["chat"]["sources"]
            assert sources, "No sources returned"
            assert all(s["document_id"] == document_id for s in sources), "Cross-document source leak"
            assert any(s.get("chunk_id") and s.get("citation_mode") != "storage_fallback" for s in sources), "Only storage fallback, no retrieval evidence"
            assert not report["chat"].get("partial_failures"), report["chat"]
            report["ok"] = True
            print(json.dumps({"ok": True, "document_id": document_id, "answer": answer, "sources": len(sources), "timings": report["timings"]}, ensure_ascii=False, indent=2))
    finally:
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
