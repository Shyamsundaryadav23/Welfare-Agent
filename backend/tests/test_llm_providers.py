"""Provider layer: Ollama (Qwen3) and OpenAI-compatible clients, retries, limits, configuration, readiness. All HTTP is mocked."""
import json
import logging
import threading

import httpx
import pytest

from app.agents.llm import (
    ConcurrencyGate, LLMInvalidOutput, LLMUnavailable, OllamaClient, OpenAICompatibleClient, UnconfiguredClient, check_llm_health,
    estimate_tokens, get_llm_client, strip_think, validate_llm_settings,
)
from app.core.config import Settings, get_settings

KEY = "sk-test-SUPERSECRET-123456"
SCHEMA = {"type": "object", "properties": {"x": {"type": "integer"}}}


def S(**kw) -> Settings:
    return Settings(secret_key="x" * 40, _env_file=None, **kw)


def ollama(handler, **kw):
    return OllamaClient("http://ollama.local:11434", kw.pop("model", "qwen3:1.7b"), 10.0, httpx.MockTransport(handler), sleep=lambda s: None, **kw)


def openai(handler, **kw):
    return OpenAICompatibleClient("https://llm.example/v1/", "hosted-model", KEY, 10.0, httpx.MockTransport(handler), sleep=lambda s: None, **kw)


def chat_reply(content, **extra):
    return httpx.Response(200, json={"message": {"role": "assistant", "content": content}, **extra})


# ---- Ollama / Qwen3 -----------------------------------------------------------------------------------------------------
def test_qwen3_request_disables_thinking_and_applies_token_limits():
    seen = {}

    def h(req):
        seen["body"] = json.loads(req.content)
        return chat_reply("Namaste", prompt_eval_count=11, eval_count=3)

    c = ollama(h, think=False, context_tokens=2048, max_output_tokens=300, temperature=0.2)
    r = c.generate_text(system="SYS", user="USR")
    b = seen["body"]
    assert r.text == "Namaste" and (r.prompt_tokens, r.completion_tokens) == (11, 3) and r.latency_ms is not None
    assert b["think"] is False and b["stream"] is False and b["model"] == "qwen3:1.7b"
    assert b["options"] == {"temperature": 0.2, "num_ctx": 2048, "num_predict": 300}
    assert b["messages"][1]["content"].endswith("/no_think") and "format" not in b
    assert c.last_usage()["prompt_tokens"] == 11


def test_json_mode_is_deterministic_and_schema_constrained_with_limits():
    seen = {}
    c = ollama(lambda r: (seen.update(b=json.loads(r.content)), chat_reply('{"x": 1}'))[1], think=False, context_tokens=2048, max_output_tokens=300)
    assert c.generate_json(system="s", user="u", schema=SCHEMA) == {"x": 1}
    assert seen["b"]["format"] == SCHEMA and seen["b"]["options"]["temperature"] == 0 and seen["b"]["options"]["num_ctx"] == 2048
    assert not seen["b"]["messages"][1]["content"].endswith("/no_think")


def test_think_blocks_are_stripped_and_budget_exhausted_thinking_is_invalid():
    assert strip_think("<think>reasoning</think>Answer") == "Answer"
    assert strip_think("<think>never closed") == ""
    assert ollama(lambda r: chat_reply("<think>x</think>\nसरल उत्तर")).generate_text(system="s", user="u").text == "सरल उत्तर"
    with pytest.raises(LLMInvalidOutput):
        ollama(lambda r: chat_reply("<think>unfinished")).generate_text(system="s", user="u")
    assert ollama(lambda r: chat_reply('<think>x</think>{"x": 2}')).generate_json(system="s", user="u", schema=SCHEMA) == {"x": 2}


@pytest.mark.parametrize("content", ["", "   ", None, 5])
def test_empty_or_malformed_text_is_invalid_output(content):
    body = {"message": {"content": content}}
    with pytest.raises(LLMInvalidOutput):
        ollama(lambda r: httpx.Response(200, json=body)).generate_text(system="s", user="u")


def test_model_switching_between_qwen3_sizes_needs_only_settings():
    big = get_llm_client(S(llm_provider="ollama", llm_model="qwen3:1.7b"))
    small = get_llm_client(S(llm_provider="ollama", llm_model="qwen3:0.6b"))
    assert (big.model, small.model) == ("qwen3:1.7b", "qwen3:0.6b") and big is not small
    assert big.think is False and small.think is False and big.context_tokens == 2048 and big.max_output_tokens == 300
    assert get_llm_client(S(llm_provider="ollama", llm_model="qwen3:1.7b")) is big            # clients (and their pool) are reused
    assert get_llm_client(S(llm_provider="ollama", llm_model="llama3.1:8b")).think is None   # non-Qwen3 models are untouched


def test_legacy_ollama_settings_still_select_the_provider():
    s = S(ollama_enabled=True, ollama_base_url="http://h:1", ollama_model="qwen2.5:7b", ollama_timeout_seconds=9)
    c = get_llm_client(s)
    assert (c.base_url, c.model, c.timeout, s.effective_llm_provider) == ("http://h:1", "qwen2.5:7b", 9, "ollama")
    assert get_llm_client(S()) is None and S().ollama_model == "qwen3:1.7b"


def test_environment_variable_names(monkeypatch):
    for k, v in {"LLM_PROVIDER": "ollama", "LLM_MODEL": "qwen3:0.6b", "OLLAMA_URL": "http://gpu-box:11434", "LLM_TIMEOUT_SECONDS": "75",
                 "LLM_MAX_OUTPUT_TOKENS": "256", "LLM_CONTEXT_TOKENS": "1536", "LLM_TEMPERATURE": "0.1", "LLM_ENABLE_HISTORY": "false"}.items():
        monkeypatch.setenv(k, v)
    s = Settings(secret_key="x" * 40, _env_file=None)
    assert (s.effective_llm_provider, s.effective_llm_model, s.ollama_base_url, s.effective_llm_timeout) == ("ollama", "qwen3:0.6b", "http://gpu-box:11434", 75)
    assert (s.llm_max_output_tokens, s.llm_context_tokens, s.llm_temperature, s.llm_enable_history) == (256, 1536, 0.1, False)
    monkeypatch.delenv("OLLAMA_URL")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://legacy:11434")
    assert Settings(secret_key="x" * 40, _env_file=None).ollama_base_url == "http://legacy:11434"


# ---- bounded retries --------------------------------------------------------------------------------------------------
def test_transient_failures_are_retried_a_bounded_number_of_times():
    calls = []

    def h(req):
        calls.append(1)
        return httpx.Response(503, text="busy") if len(calls) < 3 else chat_reply('{"x": 1}')

    assert ollama(h, max_retries=2).generate_json(system="s", user="u", schema=SCHEMA) == {"x": 1} and len(calls) == 3
    calls.clear()
    with pytest.raises(LLMUnavailable) as e:
        ollama(lambda r: (calls.append(1), httpx.Response(503))[1], max_retries=2).generate_json(system="s", user="u", schema=SCHEMA)
    assert len(calls) == 3 and e.value.code == "HTTP_ERROR"                                     # 1 try + 2 retries, then it stops


def test_connection_errors_retry_but_timeouts_and_client_errors_do_not():
    n = {"c": 0, "t": 0, "a": 0}

    def refuse(req):
        n["c"] += 1
        raise httpx.ConnectError("x")

    def slow(req):
        n["t"] += 1
        raise httpx.ReadTimeout("x")

    def forbidden(req):
        n["a"] += 1
        return httpx.Response(401)

    with pytest.raises(LLMUnavailable) as e1:
        ollama(refuse, max_retries=2).generate_text(system="s", user="u")
    with pytest.raises(LLMUnavailable) as e2:
        ollama(slow, max_retries=2).generate_text(system="s", user="u")
    with pytest.raises(LLMUnavailable) as e3:
        ollama(forbidden, max_retries=2).generate_text(system="s", user="u")
    assert (n, e1.value.code, e2.value.code, e3.value.code) == ({"c": 3, "t": 1, "a": 1}, "CONNECTION", "TIMEOUT", "AUTH")


def test_rate_limit_response_is_retried_then_reported_with_retry_after_honoured():
    sleeps, n = [], {"n": 0}

    def h(req):
        n["n"] += 1
        return httpx.Response(429, headers={"retry-after": "2"})

    c = OllamaClient("http://o", "m", 5, httpx.MockTransport(h), max_retries=1, sleep=sleeps.append)
    with pytest.raises(LLMUnavailable) as e:
        c.generate_text(system="s", user="u")
    assert e.value.code == "RATE_LIMITED" and n["n"] == 2 and sleeps == [2.0] and e.value.retryable


def test_concurrency_gate_rejects_instead_of_queueing_forever():
    gate = ConcurrencyGate(1)
    started, release = threading.Event(), threading.Event()

    def h(req):
        started.set()
        release.wait(5)
        return chat_reply("ok")

    c = OllamaClient("http://o", "m", 0.3, httpx.MockTransport(h), gate=gate)
    t = threading.Thread(target=lambda: c.generate_text(system="s", user="u"))
    t.start()
    assert started.wait(2)
    try:
        with pytest.raises(LLMUnavailable) as e:
            c.generate_text(system="s", user="u")
        assert e.value.code == "BUSY" and e.value.retryable
    finally:
        release.set()
        t.join(3)
    assert c.generate_text(system="s", user="u").text == "ok"                                    # gate was released


# ---- OpenAI-compatible hosted adapter --------------------------------------------------------------------------------
def test_openai_compatible_wire_format_and_backend_only_key():
    seen = {}

    def h(req):
        seen.update(url=str(req.url), auth=req.headers["authorization"], body=json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"x": 3}'}}], "usage": {"prompt_tokens": 7, "completion_tokens": 2}})

    c = openai(h, max_output_tokens=300, temperature=0.2)
    assert c.generate_json(system="SYS", user="U", schema=SCHEMA) == {"x": 3}
    assert seen["url"] == "https://llm.example/v1/chat/completions" and seen["auth"] == f"Bearer {KEY}"
    assert seen["body"]["response_format"] == {"type": "json_object"} and seen["body"]["max_tokens"] == 300 and seen["body"]["temperature"] == 0
    assert "JSON schema" in seen["body"]["messages"][0]["content"]
    t = c.generate_text(system="s", user="u")
    assert t.text == "{\"x\": 3}" and t.prompt_tokens == 7
    assert KEY not in repr(c)


@pytest.mark.parametrize("status,code", [(401, "AUTH"), (403, "AUTH"), (404, "MODEL_NOT_FOUND"), (429, "RATE_LIMITED"), (500, "HTTP_ERROR")])
def test_openai_compatible_errors_do_not_echo_bodies_or_keys(status, code):
    with pytest.raises(LLMUnavailable) as e:
        openai(lambda r: httpx.Response(status, text=f"leaked {KEY} internals")).generate_text(system="s", user="u")
    assert e.value.code == code and KEY not in e.value.message and "internals" not in e.value.message


@pytest.mark.parametrize("body", [{}, {"choices": []}, {"choices": [{"message": {}}]}, {"choices": [{"message": {"content": 5}}]}])
def test_openai_compatible_malformed_responses(body):
    with pytest.raises(LLMInvalidOutput):
        openai(lambda r: httpx.Response(200, json=body)).generate_text(system="s", user="u")


def test_openai_health_variants_never_leak_the_key():
    ok = openai(lambda r: httpx.Response(200, json={"data": [{"id": "hosted-model"}]})).health()
    assert ok.usable and ok.provider == "openai_compatible"
    assert not openai(lambda r: httpx.Response(200, json={"data": [{"id": "other"}]})).health().model_present
    denied = openai(lambda r: httpx.Response(401, text=KEY)).health()
    assert denied.reachable and not denied.usable and KEY not in denied.detail
    unlisted = openai(lambda r: httpx.Response(404)).health()
    assert unlisted.usable and "not verified" in unlisted.detail                                # honest about what was not checked
    def down(r): raise httpx.ConnectError("x")
    assert not openai(down).health().reachable


# ---- configuration validation --------------------------------------------------------------------------------------
def codes(s):
    return {i["code"] for i in validate_llm_settings(s)}


def test_config_validation_flags_problems_without_revealing_secrets():
    assert validate_llm_settings(S()) == []                                                      # disabled is valid
    assert codes(S(llm_provider="nonsense")) == {"UNKNOWN_PROVIDER"}
    assert {"BASE_URL_MISSING", "API_KEY_MISSING"} <= codes(S(llm_provider="openai_compatible", llm_model="m"))
    assert codes(S(llm_provider="openai_compatible", llm_model="m", llm_base_url="https://h/v1", llm_api_key=KEY)) == set()
    assert "OLLAMA_URL_INVALID" in codes(S(llm_provider="ollama", ollama_base_url="localhost"))
    assert {"CONTEXT_TOO_SMALL", "TEMPERATURE_INVALID", "MAX_OUTPUT_TOKENS_INVALID"} <= codes(
        S(llm_provider="ollama", llm_context_tokens=100, llm_temperature=9, llm_max_output_tokens=1))
    assert "OUTPUT_EXCEEDS_HALF_CONTEXT" in codes(S(llm_provider="ollama", llm_max_output_tokens=1500))
    assert KEY not in json.dumps(validate_llm_settings(S(llm_provider="openai_compatible", llm_api_key=KEY)))
    assert KEY not in repr(S(llm_api_key=KEY)) and KEY not in str(S(llm_api_key=KEY).model_dump())


def test_missing_credentials_fail_gracefully_not_by_crashing():
    c = get_llm_client(S(llm_provider="openai_compatible", llm_model="m", llm_base_url="https://h/v1"))
    assert isinstance(c, UnconfiguredClient)
    with pytest.raises(LLMUnavailable) as e:
        c.generate_text(system="s", user="u")
    assert e.value.code == "MISCONFIGURED" and "LLM_API_KEY" in e.value.message
    h = check_llm_health(S(llm_provider="openai_compatible", llm_model="m", llm_base_url="https://h/v1"))
    assert h.enabled and not h.reachable and not h.usable and "LLM_API_KEY" in h.detail


def test_startup_logs_configuration_problems_without_secrets(monkeypatch, caplog):
    monkeypatch.setenv("LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("LLM_API_KEY", KEY)
    get_settings.cache_clear()
    try:
        from app.main import create_app
        with caplog.at_level(logging.WARNING, logger="welfare"):
            create_app()
        assert "BASE_URL_MISSING" in caplog.text and KEY not in caplog.text
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_estimate_tokens_is_conservative_for_devanagari():
    assert estimate_tokens("a" * 350) < 120 and estimate_tokens("नमस्ते " * 20) > estimate_tokens("hello " * 20)


# ---- readiness endpoints ---------------------------------------------------------------------------------------------
def test_health_llm_endpoint_reports_state_and_leaks_nothing(client, monkeypatch):
    # The first request must be deterministic even when the developer's .env
    # configures Ollama for local development.
    monkeypatch.setenv("LLM_PROVIDER", "disabled")
    get_settings.cache_clear()
    d = client.get("/api/health/llm").json()
    assert d["provider"] == "disabled" and d["configured"] is False and d["usable"] is False
    monkeypatch.setenv("LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("LLM_MODEL", "hosted-model")
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("LLM_API_KEY", KEY)
    get_settings.cache_clear()
    try:
        r = client.get("/api/health/llm")
        d = r.json()
        assert d["configured"] and not d["reachable"] and not d["usable"] and "Cannot connect" in d["detail"]
        assert KEY not in r.text and "127.0.0.1" not in r.text
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
