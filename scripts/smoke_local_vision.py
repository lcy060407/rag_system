"""Verify real pixel input through the backend's configured local vision adapter."""
import asyncio
import base64
import json
from pathlib import Path
import sys
import time

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.config import load_runtime_config
from backend.rag.factory import build_model_functions


async def main():
    load_runtime_config()
    output = Path("test-results")
    output.mkdir(exist_ok=True)
    image = Image.new("RGB", (512, 512), "white")
    draw = ImageDraw.Draw(image)
    draw.polygon([(256, 30), (140, 210), (372, 210)], fill="red")
    draw.ellipse((170, 285, 342, 457), fill="blue")
    path = output / "vision-probe.jpg"
    image.save(path)
    _, vision = build_model_functions()
    started = time.monotonic()
    answer = await vision(
        'Describe the top and bottom shapes and their colors. Return JSON with keys "top" and "bottom" in English.',
        system_prompt="Inspect the actual image. Output only a JSON object, without Markdown.",
        image_data=base64.b64encode(path.read_bytes()).decode(),
        max_tokens=150, temperature=0,
    )
    result = {"answer": answer, "seconds": round(time.monotonic() - started, 2), "ok": False}
    try:
        data = json.loads(answer)
        assert "red" in data["top"].lower() and "triangle" in data["top"].lower(), data
        assert "blue" in data["bottom"].lower() and "circle" in data["bottom"].lower(), data
        result["ok"] = True
    finally:
        (output / "local-vision.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
