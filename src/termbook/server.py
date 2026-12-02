"""표준 라이브러리 http.server 기반 데모 UI + /api/ask + /api/lookup. 127.0.0.1 에만 바인딩."""
from __future__ import annotations
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from .rag import TermBook

PAGE = """<!doctype html><meta charset="utf-8"><title>TermBook</title>
<body style="font-family:sans-serif;max-width:720px;margin:2rem auto;padding:0 1rem">
<h1>TermBook</h1><p>사내 용어집·약어 질문 → 근거 인용 답변 (약어가 여러 뜻이면 모두 표시, 근거 없으면 기권)</p>
<form onsubmit="go(event)"><input id="q" style="width:75%;padding:.5rem" placeholder="예: PG가 뭐야?">
<button>질문</button></form><pre id="out" style="white-space:pre-wrap"></pre>
<script>
async function go(e) {
  e.preventDefault();
  const r = await fetch("/api/ask?q=" + encodeURIComponent(q.value));
  const j = await r.json();
  const tag = j.abstained ? "(기권)" : (j.ambiguous ? "(모호: 여러 도메인)" : "");
  out.textContent = j.text + "\\n\\n" + tag;
}
</script>"""


def make_handler(mate: TermBook):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            u = urlparse(self.path)
            qs = parse_qs(u.query)
            if u.path == "/api/ask":
                body = json.dumps(mate.ask(qs.get("q", [""])[0]).to_dict(), ensure_ascii=False)
                ctype = "application/json"
            elif u.path == "/api/lookup":
                body = json.dumps(mate.lookup(qs.get("term", [""])[0]), ensure_ascii=False)
                ctype = "application/json"
            else:
                body, ctype = PAGE, "text/html"
            data = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", ctype + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass
    return H


def serve(mate: TermBook, port: int = 8000) -> None:
    print(f"TermBook on http://127.0.0.1:{port}")
    HTTPServer(("127.0.0.1", port), make_handler(mate)).serve_forever()
