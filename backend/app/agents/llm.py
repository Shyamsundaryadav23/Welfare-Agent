"""LLM access. The LLM is OPTIONAL and is never an authority: it may interpret text and phrase answers, but every output
is schema-validated and grounded by deterministic code.

Providers (selected with LLM_PROVIDER):
  * ``ollama``             local Ollama server, no API key (default local development provider; model e.g. ``qwen3:1.7b``)
  * ``openai_compatible``  any OpenAI-compatible ``/chat/completions`` endpoint; endpoint, model and key come from settings
  * ``disabled``           no model; deterministic paths keep working

All clients implement the same small interface (``generate_json``, ``generate_text``, ``health``), so the chatbot, retrieval
pipeline and eligibility engine never depend on a specific provider. Credentials are read from settings only; they are never
logged, never put in error messages and never returned to a client.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Protocol

import httpx

from app.core.config import Settings

log = logging.getLogger("welfare.llm")

PROVIDERS = ("ollama", "openai_compatible", "disabled")
# Failures worth retrying (bounded). Timeouts are NOT retried: on slow local hardware that would only double the wait.
_TRANSIENT_STATUS = {429, 502, 503, 504}


class LLMUnavailable(Exception):
    """The model cannot be used right now.
    `code`: DISABLED | MISCONFIGURED | CONNECTION | TIMEOUT | MODEL_NOT_FOUND | AUTH | RATE_LIMITED | BUSY | HTTP_ERROR."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message

    @property
    def retryable(self) -> bool:
        return self.code in {"CONNECTION", "TIMEOUT", "RATE_LIMITED", "BUSY", "HTTP_ERROR"}


class LLMInvalidOutput(Exception):
    """The model answered, but not with usable output (unparseable JSON, empty text, wrong shape)."""


@dataclass(frozen=True)
class LLMHealth:
    enabled: bool
    reachable: bool
    model: str | None
    model_present: bool
    detail: str
    provider: str = "ollama"

    @property
    def usable(self) -> bool:
        return self.enabled and self.reachable and self.model_present


@dataclass(frozen=True)
class LLMTextResult:
    text: str
    model: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    latency_ms: int | None = None


class LLMClient(Protocol):
    model: str

    def generate_json(self, *, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]: ...

    def health(self) -> LLMHealth: ...


class ChatLLMClient(LLMClient, Protocol):
    def generate_text(self, *, system: str, user: str, max_tokens: int | None = None) -> LLMTextResult: ...


# ----------------------------------------------------------------------------------------------- helpers
_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_THINK_OPEN = re.compile(r"<think>", re.IGNORECASE)
_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


def strip_think(text: str) -> str:
    """Remove Qwen3-style reasoning blocks. An unterminated block (budget exhausted while 'thinking') yields ''."""
    out = _THINK_BLOCK.sub("", text or "")
    m = _THINK_OPEN.search(out)
    if m:
        out = out[: m.start()]
    return out.strip()


def estimate_tokens(text: str) -> int:
    """Deliberately conservative token estimate that also covers Devanagari (which tokenises far worse than ASCII)."""
    ascii_chars = sum(1 for c in text if ord(c) < 128)
    return int(ascii_chars / 3.5) + (len(text) - ascii_chars) + 1


def _parse_json_object(content: str) -> dict[str, Any]:
    try:
        parsed = json.loads(_FENCE.sub("", strip_think(content)))
    except (ValueError, TypeError) as e:
        raise LLMInvalidOutput("model did not return valid JSON") from e
    if not isinstance(parsed, dict):
        raise LLMInvalidOutput("model JSON is not an object")
    return parsed


class ConcurrencyGate:
    """Process-wide limit on simultaneous generations (a small laptop cannot serve parallel requests)."""

    def __init__(self, limit: int):
        self.limit = max(1, int(limit))
        self._sem = threading.BoundedSemaphore(self.limit)

    def acquire(self, timeout: float) -> bool:
        return self._sem.acquire(timeout=max(0.0, timeout))

    def release(self) -> None:
        self._sem.release()


class _Usage(threading.local):
    value: dict[str, Any] | None = None


class _BaseHTTPClient:
    """Shared plumbing: bounded retries, concurrency gate, per-thread usage record. Subclasses map HTTP details."""

    provider = "ollama"

    def __init__(self, model: str, timeout: float, transport: httpx.BaseTransport | None, *, max_output_tokens: int | None,
                 context_tokens: int | None, temperature: float | None, max_retries: int, gate: ConcurrencyGate | None,
                 sleep: Callable[[float], None]):
        self.model, self.timeout = model, timeout
        self.max_output_tokens, self.context_tokens, self.temperature = max_output_tokens, context_tokens, temperature
        self.max_retries, self._gate, self._sleep = max(0, max_retries), gate, sleep
        self._client = httpx.Client(timeout=httpx.Timeout(timeout, connect=min(5.0, timeout)), transport=transport)
        self._usage = _Usage()

    def _status_error(self, status: int) -> LLMUnavailable | None:
        if status == 404:
            return LLMUnavailable("MODEL_NOT_FOUND", f"Model '{self.model}' is not available")
        if status in (401, 403):
            return LLMUnavailable("AUTH", "The language model service rejected the configured credentials")
        if status == 429:
            return LLMUnavailable("RATE_LIMITED", "The language model service is rate-limiting requests; try again shortly")
        if status >= 400:
            return LLMUnavailable("HTTP_ERROR", f"Language model service returned HTTP {status}")
        return None

    def _headers(self) -> dict[str, str]:
        return {}

    def _request(self, method: str, url: str, **kw) -> httpx.Response:
        """One logical request with at most `max_retries` retries, and only for transient failures."""
        attempts = 1 + self.max_retries
        last: LLMUnavailable | None = None
        for attempt in range(attempts):
            retry_after = 0.0
            try:
                resp = self._client.request(method, url, headers=self._headers(), **kw)
            except httpx.TimeoutException as e:
                raise LLMUnavailable("TIMEOUT", f"Language model did not respond within {self.timeout:g}s") from e
            except httpx.TransportError as e:  # connection refused, DNS, TLS ...
                last = LLMUnavailable("CONNECTION", "Cannot connect to the language model service")
                last.__cause__ = e
            else:
                err = self._status_error(resp.status_code)
                if err is None:
                    return resp
                last = err
                if resp.status_code not in _TRANSIENT_STATUS:
                    raise err
                try:
                    retry_after = min(5.0, float(resp.headers.get("retry-after", 0)))
                except ValueError:
                    retry_after = 0.0
            if attempt + 1 < attempts:
                self._sleep(max(retry_after, min(4.0, 0.5 * (2 ** attempt))))
        assert last is not None
        raise last

    def _generate(self, url: str, body: dict[str, Any]) -> httpx.Response:
        if self._gate is not None and not self._gate.acquire(timeout=self.timeout):
            raise LLMUnavailable("BUSY", "The language model is busy with other requests; try again shortly")
        try:
            return self._request("POST", url, json=body)
        finally:
            if self._gate is not None:
                self._gate.release()

    def _record(self, started: float, prompt: int | None, completion: int | None) -> None:
        self._usage.value = {"latency_ms": int((time.perf_counter() - started) * 1000), "prompt_tokens": prompt,
                             "completion_tokens": completion, "model": self.model}

    def last_usage(self) -> dict[str, Any] | None:
        """Latency / token counts of the most recent generation on THIS thread (None if none yet)."""
        return self._usage.value


# ----------------------------------------------------------------------------------------------- Ollama
class OllamaClient(_BaseHTTPClient):
    """Minimal client for Ollama's documented HTTP API (`/api/chat`, `/api/tags`, `/api/embed`).

    `think=False` asks Ollama to skip Qwen3's reasoning phase (its tokens would otherwise eat the output budget);
    `<think>` blocks are also stripped from any text that still contains them."""

    provider = "ollama"

    def __init__(self, base_url: str, model: str, timeout: float = 30.0, transport: httpx.BaseTransport | None = None, *,
                 max_output_tokens: int | None = None, context_tokens: int | None = None, temperature: float | None = None,
                 max_retries: int = 0, think: bool | None = None, gate: ConcurrencyGate | None = None,
                 sleep: Callable[[float], None] = time.sleep):
        super().__init__(model, timeout, transport, max_output_tokens=max_output_tokens, context_tokens=context_tokens,
                         temperature=temperature, max_retries=max_retries, gate=gate, sleep=sleep)
        self.base_url, self.think = base_url.rstrip("/"), think

    def _status_error(self, status: int) -> LLMUnavailable | None:
        if status == 404:
            return LLMUnavailable("MODEL_NOT_FOUND", f"Model '{self.model}' is not available; run `ollama pull {self.model}`")
        return super()._status_error(status)

    def _options(self, *, deterministic: bool, max_tokens: int | None) -> dict[str, Any]:
        opts: dict[str, Any] = ({"temperature": 0, "seed": 0} if deterministic
                                else {"temperature": self.temperature if self.temperature is not None else 0.2})
        if self.context_tokens:
            opts["num_ctx"] = self.context_tokens
        limit = max_tokens or self.max_output_tokens
        if limit:
            opts["num_predict"] = limit
        return opts

    def _body(self, system: str, user: str, *, deterministic: bool, max_tokens: int | None, schema: dict | None) -> dict[str, Any]:
        body: dict[str, Any] = {"model": self.model, "stream": False,
                                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                                "options": self._options(deterministic=deterministic, max_tokens=max_tokens)}
        if schema is not None:
            body["format"] = schema
        if self.think is not None:
            body["think"] = self.think
        return body

    def _chat(self, body: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        started = time.perf_counter()
        resp = self._generate(f"{self.base_url}/api/chat", body)
        try:
            data = resp.json()
            content = data["message"]["content"]
            if not isinstance(content, str):
                raise TypeError("content is not text")
        except (ValueError, KeyError, TypeError) as e:
            raise LLMInvalidOutput("model response was malformed") from e
        self._record(started, data.get("prompt_eval_count"), data.get("eval_count"))
        return content, data

    def generate_json(self, *, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        content, _ = self._chat(self._body(system, user, deterministic=True, max_tokens=None, schema=schema))
        return _parse_json_object(content)

    def generate_text(self, *, system: str, user: str, max_tokens: int | None = None) -> LLMTextResult:
        is_qwen3 = self.model.lower().startswith("qwen3")
        if self.think is False and is_qwen3:
            user = f"{user}\n/no_think"  # Qwen3 soft switch; belt-and-braces for Ollama builds that ignore `think`
        body = self._body(system, user, deterministic=False, max_tokens=max_tokens, schema=None)
        # Natural-language explanations use the configured conversational temperature;
        # do not inherit the deterministic temperature used by JSON extraction calls.
        if is_qwen3 and self.temperature is None:
            body["options"]["temperature"] = 0.2
        content, data = self._chat(body)
        text = strip_think(content)
        if not text:
            raise LLMInvalidOutput("model returned no usable text")
        u = self._usage.value or {}
        return LLMTextResult(text, self.model, data.get("prompt_eval_count"), data.get("eval_count"), u.get("latency_ms"))

    def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        resp = self._request("POST", f"{self.base_url}/api/embed", json={"model": model, "input": texts})
        try:
            return [list(map(float, v)) for v in resp.json()["embeddings"]]
        except (ValueError, KeyError, TypeError) as e:
            raise LLMInvalidOutput("embedding response malformed") from e

    def health(self) -> LLMHealth:
        try:
            names = [m.get("name", "") for m in self._request("GET", f"{self.base_url}/api/tags").json().get("models", [])]
        except LLMUnavailable as e:
            return LLMHealth(True, False, self.model, False, e.message, self.provider)
        except (ValueError, AttributeError):
            return LLMHealth(True, False, self.model, False, "Ollama returned an unexpected response", self.provider)
        present = any(n == self.model or n == f"{self.model}:latest" or n.split(":")[0] == self.model for n in names)
        return LLMHealth(True, True, self.model, present,
                         "ready" if present else f"Ollama is running but model '{self.model}' is not downloaded; run `ollama pull {self.model}`",
                         self.provider)


# ----------------------------------------------------------------------------------------------- OpenAI-compatible
class OpenAICompatibleClient(_BaseHTTPClient):
    """Client for any OpenAI-compatible `/chat/completions` endpoint. The key is only ever sent as a bearer header."""

    provider = "openai_compatible"

    def __init__(self, base_url: str, model: str, api_key: str, timeout: float = 30.0, transport: httpx.BaseTransport | None = None, *,
                 max_output_tokens: int | None = None, context_tokens: int | None = None, temperature: float | None = None,
                 max_retries: int = 0, gate: ConcurrencyGate | None = None, sleep: Callable[[float], None] = time.sleep):
        super().__init__(model, timeout, transport, max_output_tokens=max_output_tokens, context_tokens=context_tokens,
                         temperature=temperature, max_retries=max_retries, gate=gate, sleep=sleep)
        self.base_url, self._api_key = base_url.rstrip("/"), api_key

    def __repr__(self) -> str:  # never expose the key through repr/logging of the client object
        return f"OpenAICompatibleClient(base_url={self.base_url!r}, model={self.model!r}, api_key=***)"

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"}

    def _completion(self, system: str, user: str, *, json_mode: bool, max_tokens: int | None, temperature: float) -> tuple[str, dict]:
        body: dict[str, Any] = {"model": self.model, "temperature": temperature,
                                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        limit = max_tokens or self.max_output_tokens
        if limit:
            body["max_tokens"] = limit
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        started = time.perf_counter()
        resp = self._generate(f"{self.base_url}/chat/completions", body)
        try:
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise TypeError("content is not text")
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise LLMInvalidOutput("model response was malformed") from e
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        self._record(started, usage.get("prompt_tokens"), usage.get("completion_tokens"))
        return content, usage

    def generate_json(self, *, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        system = f"{system}\n\nRespond with ONE JSON object that conforms to this JSON schema, and nothing else:\n{json.dumps(schema)}"
        content, _ = self._completion(system, user, json_mode=True, max_tokens=None, temperature=0)
        return _parse_json_object(content)

    def generate_text(self, *, system: str, user: str, max_tokens: int | None = None) -> LLMTextResult:
        temp = self.temperature if self.temperature is not None else 0.2
        content, usage = self._completion(system, user, json_mode=False, max_tokens=max_tokens, temperature=temp)
        text = strip_think(content)
        if not text:
            raise LLMInvalidOutput("model returned no usable text")
        u = self._usage.value or {}
        return LLMTextResult(text, self.model, usage.get("prompt_tokens"), usage.get("completion_tokens"), u.get("latency_ms"))

    def health(self) -> LLMHealth:
        try:
            resp = self._client.get(f"{self.base_url}/models", headers=self._headers())
        except httpx.TimeoutException:
            return LLMHealth(True, False, self.model, False, f"Language model did not respond within {self.timeout:g}s", self.provider)
        except httpx.TransportError:
            return LLMHealth(True, False, self.model, False, "Cannot connect to the language model service", self.provider)
        if resp.status_code in (401, 403):
            return LLMHealth(True, True, self.model, False, "The service rejected the configured credentials", self.provider)
        if resp.status_code in (404, 405):  # endpoint reachable but does not list models
            return LLMHealth(True, True, self.model, True,
                             "reachable; this endpoint does not list models, so the model id is not verified", self.provider)
        if resp.status_code >= 400:
            return LLMHealth(True, False, self.model, False, f"Language model service returned HTTP {resp.status_code}", self.provider)
        try:
            ids = [m.get("id", "") for m in resp.json().get("data", [])]
        except (ValueError, AttributeError):
            return LLMHealth(True, True, self.model, True, "reachable; model list unreadable, so the model id is not verified", self.provider)
        present = self.model in ids
        return LLMHealth(True, True, self.model, present, "ready" if present else f"Model '{self.model}' is not offered by this endpoint",
                         self.provider)


class UnconfiguredClient:
    """Selected provider is incomplete (e.g. missing key). Every call fails cleanly with MISCONFIGURED; never crashes the app."""

    def __init__(self, provider: str, model: str, reason: str):
        self.provider, self.model, self._reason = provider, model, reason

    def generate_json(self, **_: Any) -> dict[str, Any]:
        raise LLMUnavailable("MISCONFIGURED", self._reason)

    def generate_text(self, **_: Any) -> LLMTextResult:
        raise LLMUnavailable("MISCONFIGURED", self._reason)

    def last_usage(self) -> None:
        return None

    def health(self) -> LLMHealth:
        return LLMHealth(True, False, self.model, False, self._reason, self.provider)


# ----------------------------------------------------------------------------------------------- configuration
def validate_llm_settings(s: Settings) -> list[dict[str, str]]:
    """Static configuration problems, WITHOUT contacting any service and without revealing any secret value.
    Each issue: {code, severity: error|warning, message}."""
    issues: list[dict[str, str]] = []

    def add(code: str, severity: str, message: str) -> None:
        issues.append({"code": code, "severity": severity, "message": message})

    provider = s.effective_llm_provider
    if provider not in PROVIDERS:
        add("UNKNOWN_PROVIDER", "error", f"LLM_PROVIDER must be one of {', '.join(PROVIDERS)}")
        return issues
    if provider == "disabled":
        return issues
    if not s.effective_llm_model:
        add("MODEL_MISSING", "error", "LLM_MODEL is not set")
    if provider == "ollama" and not re.match(r"^https?://", s.ollama_base_url or ""):
        add("OLLAMA_URL_INVALID", "error", "OLLAMA_URL must start with http:// or https://")
    if provider == "openai_compatible":
        if not (s.llm_base_url and re.match(r"^https?://", s.llm_base_url)):
            add("BASE_URL_MISSING", "error", "LLM_BASE_URL must be set to an http(s) endpoint for openai_compatible")
        if s.llm_api_key is None or not s.llm_api_key.get_secret_value().strip():
            add("API_KEY_MISSING", "error", "LLM_API_KEY is not set (hosted providers need a backend-side key)")
    if s.effective_llm_timeout <= 0:
        add("TIMEOUT_INVALID", "error", "LLM_TIMEOUT_SECONDS must be positive")
    if s.llm_max_output_tokens < 16:
        add("MAX_OUTPUT_TOKENS_INVALID", "error", "LLM_MAX_OUTPUT_TOKENS must be at least 16")
    if s.llm_context_tokens < 512:
        add("CONTEXT_TOO_SMALL", "error", "LLM_CONTEXT_TOKENS must be at least 512")
    elif s.llm_max_output_tokens > s.llm_context_tokens // 2:
        add("OUTPUT_EXCEEDS_HALF_CONTEXT", "warning",
            "LLM_MAX_OUTPUT_TOKENS is more than half of LLM_CONTEXT_TOKENS; little room is left for evidence")
    if not 0.0 <= s.llm_temperature <= 2.0:
        add("TEMPERATURE_INVALID", "error", "LLM_TEMPERATURE must be between 0 and 2")
    if s.llm_max_concurrency < 1:
        add("CONCURRENCY_INVALID", "error", "LLM_MAX_CONCURRENCY must be at least 1")
    return issues


_GATES: dict[int, ConcurrencyGate] = {}
_CLIENTS: dict[tuple, Any] = {}
_LOCK = threading.Lock()


def _gate_for(limit: int) -> ConcurrencyGate:
    with _LOCK:
        return _GATES.setdefault(limit, ConcurrencyGate(limit))


def _build(settings: Settings, *, timeout: float | None = None, retries: int | None = None, gated: bool = True):
    provider, model = settings.effective_llm_provider, settings.effective_llm_model
    errors = [i for i in validate_llm_settings(settings) if i["severity"] == "error"]
    if errors:
        return UnconfiguredClient(provider, model, errors[0]["message"])
    t = timeout if timeout is not None else settings.effective_llm_timeout
    common = dict(max_output_tokens=settings.llm_max_output_tokens, context_tokens=settings.llm_context_tokens,
                  temperature=settings.llm_temperature, max_retries=settings.llm_max_retries if retries is None else retries,
                  gate=_gate_for(settings.llm_max_concurrency) if gated else None)
    if provider == "ollama":
        return OllamaClient(settings.ollama_base_url, model, t, think=False if model.lower().startswith("qwen3") else None, **common)
    return OpenAICompatibleClient(settings.llm_base_url or "", model, settings.llm_api_key.get_secret_value(), t, **common)  # type: ignore[union-attr]


def get_llm_client(settings: Settings):
    """None means the language model is disabled; the application keeps working without it. Clients are reused so the
    HTTP connection pool and the concurrency gate are shared across requests."""
    if settings.effective_llm_provider == "disabled":
        return None
    key = (settings.effective_llm_provider, settings.effective_llm_model, settings.ollama_base_url, settings.llm_base_url,
           settings.llm_api_key.get_secret_value() if settings.llm_api_key else None, settings.effective_llm_timeout,
           settings.llm_max_output_tokens, settings.llm_context_tokens, settings.llm_temperature, settings.llm_max_retries,
           settings.llm_max_concurrency)
    with _LOCK:
        client = _CLIENTS.get(key)
    if client is None:
        client = _build(settings)
        with _LOCK:
            _CLIENTS[key] = client
    return client


def disabled_health(settings: Settings | None = None) -> LLMHealth:
    return LLMHealth(False, False, None, False,
                     "Language model integration is disabled (set LLM_PROVIDER=ollama to enable it)", "disabled")


def check_llm_health(settings: Settings, timeout: float = 3.0) -> LLMHealth:
    """Readiness: is the provider configured and reachable, and is the model available? Short timeout, no retries, no secrets."""
    if settings.effective_llm_provider == "disabled":
        return disabled_health(settings)
    client = _build(settings, timeout=timeout, retries=0, gated=False)
    try:
        return client.health()
    except Exception:  # noqa: BLE001 - a readiness probe must never raise
        log.exception("LLM health probe failed unexpectedly")
        return LLMHealth(True, False, settings.effective_llm_model, False, "Health probe failed", settings.effective_llm_provider)
