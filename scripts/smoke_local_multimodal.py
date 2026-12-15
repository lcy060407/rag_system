"""Real PDF -> image/table/equation indexing -> grounded chat and image delivery."""
import argparse
import json
from pathlib import Path
import time

import httpx
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image, ImageDraw
from reportlab.pdfgen import canvas
from reportlab.platypus import Table, TableStyle


def make_fixture(output):
    image = Image.new("RGB", (512, 512), "white")
    draw = ImageDraw.Draw(image)
    draw.polygon([(256, 30), (140, 210), (372, 210)], fill="red")
    draw.ellipse((170, 285, 342, 457), fill="blue")
    picture = output / "geometry.png"
    image.save(picture)
    formula = output / "formula.png"
    figure = plt.figure(figsize=(5, 1))
    figure.text(.1, .3, r"$Q = 7x^{2} + 13$", fontsize=34)
    figure.savefig(formula, dpi=160, bbox_inches="tight", facecolor="white")
    plt.close(figure)
    pdf = output / "multimodal-fixture.pdf"
    page = canvas.Canvas(str(pdf))
    page.setFont("Helvetica-Bold", 18)
    page.drawString(50, 780, "Multimodal verification: geometry")
    page.setFont("Helvetica", 12)
    page.drawString(50, 745, "Inspect Figure 1 to identify the shapes, colors and relative positions.")
    page.drawImage(str(picture), 115, 300, width=360, height=360)
    page.drawString(180, 270, "Figure 1. Geometry panel.")
    page.showPage()
    page.setFont("Helvetica-Bold", 18)
    page.drawString(50, 780, "Multimodal verification: sensor readings")
    page.setFont("Helvetica", 12)
    page.drawString(50, 745, "The following table records the measured values for two sensors.")
    table = Table([["Sensor", "Reading"], ["Orion", "17"], ["Vega", "29"]],
                  colWidths=[200, 200], rowHeights=50)
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, "black"),
                               ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
                               ("FONTSIZE", (0, 0), (-1, -1), 16),
                               ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    table.wrapOn(page, 400, 150)
    table.drawOn(page, 90, 510)
    page.drawString(180, 475, "Table 1. Sensor measurements.")
    page.showPage()
    page.setFont("Helvetica-Bold", 18)
    page.drawString(50, 780, "Multimodal verification: calibration rule")
    page.setFont("Helvetica", 12)
    page.drawString(50, 745, "Use the displayed equation to compute the output from the input.")
    page.drawImage(str(formula), 100, 570, width=390, height=100, preserveAspectRatio=True)
    page.drawString(190, 535, "Equation 1. Calibration rule.")
    page.save()
    return pdf


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--document-id")
    parser.add_argument("--query-only", action="store_true")
    args = parser.parse_args()
    if args.query_only and not args.document_id:
        parser.error("--query-only requires --document-id")
    output = Path("test-results/multimodal")
    output.mkdir(parents=True, exist_ok=True)
    report = {"ok": False, "query_only": args.query_only, "chats": {}, "timings": {}}
    try:
        with httpx.Client(base_url=args.base_url, timeout=7200) as client:
            status = client.get("/api/rag/status")
            status.raise_for_status()
            report["status"] = status.json()
            assert report["status"]["multimodal"]["enabled"]
            assert report["status"]["multimodal"]["force_multimodal"]
            assert report["status"]["retrieval"]["rerank_enabled"]
            assert report["status"]["retrieval"]["rerank_provider"] == "local"
            pdf = make_fixture(output)
            document_id = args.document_id
            if not document_id:
                with pdf.open("rb") as file:
                    uploaded = client.post("/api/upload", files={"file": (
                        f"multimodal_{time.time_ns()}.pdf", file, "application/pdf")})
                uploaded.raise_for_status()
                document_id = uploaded.json()["document"]["id"]
            report["document_id"] = document_id
            print(f"Document: {document_id}", flush=True)
            if not args.query_only:
                started = time.monotonic()
                processed = client.post(f"/api/documents/{document_id}/process")
                report["process"] = processed.json()
                processed.raise_for_status()
                report["timings"]["process"] = round(time.monotonic() - started, 2)
                data = report["process"]
                assert data["document"]["status"] == "ready_for_chat", data
                assert data["text_indexed"] and data["multimodal_status"] == "processed", data
                assert data["image_status"] == "processed", data
                assert data["table_status"] == "processed", data
                assert "processed" in (data["equation_status"], data["formula_status"]), data
                assert data["multimodal_warnings_count"] == 0, data
                print("Image, table and equation indexing: PASS", flush=True)
            cases = [
                ("image", "图1中，上方和下方分别是什么形状、什么颜色？请引用该图片。", True, ["红", "三角", "蓝", "圆"]),
                ("table", "表1中 Orion 和 Vega 的 Reading 数值分别是多少？请引用表格图片。", True, ["17", "29"]),
                ("equation", "根据文档的校准公式，当 x=3 时 Q 等于多少？请给出公式和计算结果。", True, ["76"]),
            ]
            for name, question, vision, expected in cases:
                calls_before = client.get("/api/rag/status").json()["retrieval"]["successful_calls"]
                started = time.monotonic()
                response = client.post("/api/chat", json={
                    "document_id": document_id, "question": question, "mode": "hybrid",
                    "vlm_enhanced": vision, "use_profile": False, "use_memory": False,
                })
                report["chats"][name] = response.json()
                response.raise_for_status()
                chat = report["chats"][name]
                rerank = client.get("/api/rag/status").json()["retrieval"]
                assert rerank["successful_calls"] > calls_before, "No real rerank call during this query"
                assert rerank["rerank_last_error"] is None, rerank
                report.setdefault("rerank_checks", {})[name] = rerank
                report["timings"][name] = round(time.monotonic() - started, 2)
                assert all(value in chat["answer"] for value in expected), chat["answer"]
                assert "[图片不可用]" not in chat["answer"], chat["answer"]
                assert chat["sources"] and not chat["partial_failures"], chat
                assert all(s["document_id"] == document_id for s in chat["sources"])
                assert any(s["citation_mode"] == "retrieval_context" for s in chat["sources"])
                if name in {"image", "table"}:
                    assert chat["inline_image_refs"], "No inline image citation"
                    assert chat["related_images"], "No deliverable images"
                    assert any(
                        image["source_type"] == name and image["image_id"] in chat["inline_image_refs"]
                        for image in chat["related_images"]
                    ), f"Inline citation must point to the actual {name} asset"
                    for image in chat["related_images"]:
                        assert image["document_id"] == document_id
                        asset = client.get(image["url"])
                        asset.raise_for_status()
                        assert asset.headers["content-type"].startswith("image/")
                print(f"{name}: PASS ({report['timings'][name]}s)", flush=True)
            report["ok"] = True
    finally:
        filename = "query-after-restart.json" if args.query_only else "e2e.json"
        (output / filename).write_text(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
