"""Serve the local Next.js export without retaining stale pages across builds."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "frontend" / "out"


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def translate_path(self, path):
        file = Path(super().translate_path(path))
        if not file.suffix and file.with_suffix(".html").is_file():
            return str(file.with_suffix(".html"))
        return str(file)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store, max-age=0")
        super().end_headers()


if __name__ == "__main__":
    if not (ROOT / "index.html").is_file():
        raise SystemExit("Build the frontend first: cd frontend && npm run build")
    ThreadingHTTPServer(("127.0.0.1", 3000), Handler).serve_forever()
