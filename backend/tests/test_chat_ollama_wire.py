"""Real HTTP path (OllamaClient -> socket -> server) against a STUB Ollama server. This validates our wire format, settings plumbing
and the `get_llm` dependency end to end. The stub is NOT a model: it proves nothing about answer quality."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.agents.llm import _CLIENTS
from app.core.config import get_settings
from app.core.enums import Role, ReviewStatus as RS
from app.core.ratelimit import chat_limiter
from app.retrieval import store
from app.retrieval.extract import extract_text
from tests.test_workflow import BASE

REQUESTS: list[dict] = []


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self._send(200, {"models": [{"name": "qwen3:1.7b"}]}) if self.path == "/api/tags" else self._send(404, {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        REQUESTS.append(body)
        if self.path != "/api/chat":
            return self._send(404, {})
        user = body["messages"][1]["content"]
        if body.get("format") and "answerable" in json.dumps(body["format"]):
            ans = {"answerable": True, "answer": "You need an Aadhaar card and a bank passbook.", "cited": [1]} if "[1]" in user else \
                  {"answerable": False, "answer": "", "cited": []}
            return self._send(200, {"message": {"content": json.dumps(ans)}, "prompt_eval_count": 321, "eval_count": 17})
        self._send(200, {"message": {"content": "<think>hmm</think>Demo Income Support: see the structured results below."}, "prompt_eval_count": 50, "eval_count": 9})


@pytest.fixture
def stub(monkeypatch):
    REQUESTS.clear()
    srv = HTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    for k, v in {
        "LLM_PROVIDER": "ollama",
        "LLM_MODEL": "qwen3:1.7b",
        "OLLAMA_URL": f"http://127.0.0.1:{srv.server_port}",
        "DEMO_MODE": "true",
        "CHAT_RATE_LIMIT_PER_MINUTE": "1000",
        "LLM_TEMPERATURE": "0.2",
    }.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    _CLIENTS.clear()
    print("\nDEBUG fixture temperature:", get_settings().llm_temperature)
    chat_limiter.reset()
    yield srv
    srv.shutdown()
    get_settings.cache_clear()
    _CLIENTS.clear()


def test_full_stack_over_real_http_to_a_stub_ollama(client, stub, demo, db, embedder, make_user, make_stateful_citizen, make_scheme, make_source, auth):
    u = make_user(Role.CITIZEN)
    make_stateful_citizen(BASE, user=u, days_ago=400)
    s = make_scheme(code="PENSION", name="Old Age Pension")
    src = make_source(s, status=RS.VERIFIED, url="https://example.org/pension")
    store.ingest_document(db, src, extract_text(b"Applicants must submit an Aadhaar card and a bank passbook.", "text/plain"), embedder, title="t", field="documents_text")
    db.commit()
    h = auth(u)

    st = client.get("/api/chat/status", headers=h).json()
    print("\nDEBUG all Ollama requests:")
    for i, req in enumerate(REQUESTS):
        print(
            i,
            "temperature =", req.get("options", {}).get("temperature"),
            "think =", req.get("think"),
            "prompt ending =", req.get("messages", [{}, {}])[1].get("content", "")[-40:],
        )
    assert st["llm"]["provider"] == "ollama" and st["llm"]["usable"] and st["llm"]["model"] == "qwen3:1.7b"

    r = client.post("/api/chat/messages", headers=h, json={"message": "What documents are required for Old Age Pension?"}).json()
    assert r["status"] == "answered" and "Aadhaar" in r["text"] and r["citations"][0]["source_url"] == "https://example.org/pension"
    assert r["llm"]["prompt_tokens"] == 321 and r["llm"]["completion_tokens"] == 17 and r["llm"]["model"] == "qwen3:1.7b"
    body = REQUESTS[-1]                                                      # what actually went over the wire to Ollama
    assert body["model"] == "qwen3:1.7b" and body["stream"] is False and body["think"] is False
    assert body["options"] == {"temperature": 0, "seed": 0, "num_ctx": 2048, "num_predict": 300}
    assert body["format"]["required"] == ["answerable", "answer", "cited"] and "<evidence>" in body["messages"][1]["content"]

    e = client.post("/api/chat/messages", headers=h, json={"message": "Am I eligible for Demo Income Support?"}).json()
    print("\nDEBUG fixture setting:", get_settings().llm_temperature)
    print("DEBUG request count:", len(REQUESTS))

    for i, req in enumerate(REQUESTS):
        print(f"\nREQUEST {i + 1}")
        print("URL-independent body:", req)
    assert e["status"] == "eligibility" and e["degraded"] is None and e["text"].startswith("Demo Income Support")      # <think> stripped
    text_request = next(
        req for req in REQUESTS
        if req["messages"][1]["content"].endswith("/no_think")
    )

    assert "<think>" not in e["text"]
    assert text_request["options"]["temperature"] == 0.2
    assert text_request["messages"][1]["content"].endswith("/no_think")    
    assert next(x for x in e["eligibility"]["results"] if x["scheme_code"] == "SYN-INCOME-SUPPORT")["status"] == "NOT_ELIGIBLE"


def test_unreachable_ollama_gives_a_typed_retryable_error_not_a_crash(client, monkeypatch, demo, make_user, make_stateful_citizen, auth, db, embedder, make_scheme, make_source):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("LLM_MAX_RETRIES", "0")
    monkeypatch.setenv("DEMO_MODE", "true")
    get_settings.cache_clear()
    _CLIENTS.clear()
    chat_limiter.reset()
    try:
        u = make_user(Role.CITIZEN)
        make_stateful_citizen(BASE, user=u)
        s = make_scheme(code="PENSION", name="Old Age Pension")
        src = make_source(s, status=RS.VERIFIED, url="https://example.org/pension")
        store.ingest_document(db, src, extract_text(b"Applicants must submit an Aadhaar card.", "text/plain"), embedder, title="t", field="documents_text")
        db.commit()
        r = client.post("/api/chat/messages", headers=auth(u), json={"message": "What documents are required for Old Age Pension?"})
        d = r.json()
        assert r.status_code == 200 and d["error"]["code"] == "LLM_CONNECTION" and d["error"]["retryable"] and d["citations"]
        assert "127.0.0.1" not in r.text
    finally:
        get_settings.cache_clear()
        _CLIENTS.clear()
