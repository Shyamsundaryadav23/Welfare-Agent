import json

import httpx
import pytest

from app.agents.llm import LLMInvalidOutput, LLMUnavailable, OllamaClient, disabled_health, get_llm_client
from app.core.config import Settings

SCHEMA = {"type": "object", "properties": {"x": {"type": "integer"}}}


def client_with(handler, model="llama3.1:8b", timeout=12.0):
    return OllamaClient("http://ollama.local:11434/", model, timeout, transport=httpx.MockTransport(handler))


def chat_reply(content):
    return httpx.Response(200, json={"message": {"role": "assistant", "content": content}})


def test_request_is_built_per_the_ollama_chat_api():
    seen = {}

    def handler(req: httpx.Request):
        seen.update(url=str(req.url), method=req.method, body=json.loads(req.content))
        return chat_reply('{"x": 1}')

    out = client_with(handler).generate_json(system="SYS", user="USR", schema=SCHEMA)
    assert out == {"x": 1}
    assert seen["url"] == "http://ollama.local:11434/api/chat" and seen["method"] == "POST"
    b = seen["body"]
    assert b["model"] == "llama3.1:8b" and b["stream"] is False and b["format"] == SCHEMA          # JSON-schema constrained output
    assert b["options"] == {"temperature": 0, "seed": 0}                                           # deterministic decoding
    assert b["messages"] == [{"role": "system", "content": "SYS"}, {"role": "user", "content": "USR"}]


def test_configured_timeout_is_applied():
    c = client_with(lambda r: chat_reply("{}"), timeout=7.5)
    assert c._client.timeout.read == 7.5 and c._client.timeout.connect == 5.0


@pytest.mark.parametrize("content", ["not json", "[1, 2]", '"text"', "", "{'single': 'quotes'}"])
def test_malformed_model_output_is_invalid_output(content):
    with pytest.raises(LLMInvalidOutput):
        client_with(lambda r: chat_reply(content)).generate_json(system="s", user="u", schema=SCHEMA)


@pytest.mark.parametrize("body", [{}, {"message": {}}, {"message": "x"}, {"response": "{}"}])
def test_unexpected_response_shape_is_invalid_output(body):
    with pytest.raises(LLMInvalidOutput):
        client_with(lambda r: httpx.Response(200, json=body)).generate_json(system="s", user="u", schema=SCHEMA)


def test_failures_map_to_unavailable_with_codes():
    def refuse(req): raise httpx.ConnectError("refused")
    def slow(req): raise httpx.ReadTimeout("slow")
    cases = [(refuse, "CONNECTION"), (slow, "TIMEOUT"),
             (lambda r: httpx.Response(404, json={"error": "model 'llama3.1:8b' not found"}), "MODEL_NOT_FOUND"),
             (lambda r: httpx.Response(500, text="Traceback: secret internals"), "HTTP_ERROR"),
             (lambda r: httpx.Response(503, text="busy"), "HTTP_ERROR")]
    for handler, code in cases:
        with pytest.raises(LLMUnavailable) as e:
            client_with(handler).generate_json(system="s", user="u", schema=SCHEMA)
        assert e.value.code == code
        assert "secret internals" not in e.value.message                                           # upstream bodies are not echoed
    with pytest.raises(LLMUnavailable) as e:
        client_with(cases[2][0]).generate_json(system="s", user="u", schema=SCHEMA)
    assert "ollama pull llama3.1:8b" in e.value.message                                           # actionable setup hint


def tags(*names):
    return lambda req: httpx.Response(200, json={"models": [{"name": n} for n in names]})


def test_health_reports_reachability_and_model_presence():
    assert client_with(tags("llama3.1:8b", "other:1b")).health().usable
    h = client_with(tags("mistral:7b")).health()
    assert h.reachable and not h.model_present and not h.usable and "not downloaded" in h.detail
    c = client_with(tags("llama3:latest"), model="llama3")
    assert c.health().model_present                                                                # bare name matches ':latest'
    def down(req): raise httpx.ConnectError("x")
    h = client_with(down).health()
    assert h.enabled and not h.reachable and not h.usable and "Cannot connect" in h.detail


def test_embed_endpoint():
    seen = {}

    def handler(req):
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={"embeddings": [[0.1, 0.2], [0.3, 0.4]]})

    assert client_with(handler).embed("nomic-embed-text", ["a", "b"]) == [[0.1, 0.2], [0.3, 0.4]]
    assert seen["body"] == {"model": "nomic-embed-text", "input": ["a", "b"]}
    with pytest.raises(LLMInvalidOutput):
        client_with(lambda r: httpx.Response(200, json={"oops": 1})).embed("m", ["a"])


def test_settings_drive_client_creation_and_disabled_mode():
    # Do not let the developer's local .env select a provider in this unit test.
    off = Settings(secret_key="x" * 40, _env_file=None, llm_provider="disabled")
    assert off.ollama_enabled is False and get_llm_client(off) is None and not disabled_health(off).usable
    on = Settings(secret_key="x" * 40, _env_file=None, ollama_enabled=True, ollama_base_url="http://h:1", ollama_model="qwen2.5:7b", ollama_timeout_seconds=9)    
    c = get_llm_client(on)
    assert (c.base_url, c.model, c.timeout) == ("http://h:1", "qwen2.5:7b", 9)
