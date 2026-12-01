"""Test doubles for the chat layer. AUTOMATED tests use these; no model, network or API key is needed."""
from __future__ import annotations

from typing import Any, Callable

from app.agents.llm import LLMHealth, LLMTextResult


class ScriptedLLM:
    """`json` / `text`: a value, an Exception (raised), or a callable(system, user[, schema]) -> value. A list is consumed in order
    (last repeats). Records every call so tests can assert on prompts."""

    model = "fake-qwen3:1.7b"

    def __init__(self, json: Any = None, text: Any = None):
        self._json, self._text, self.calls = json, text, []

    @staticmethod
    def _resolve(spec: Any, n: int, *args) -> Any:
        if isinstance(spec, list):
            spec = spec[min(n, len(spec) - 1)]
        if callable(spec) and not isinstance(spec, Exception):
            spec = spec(*args)
        if isinstance(spec, Exception):
            raise spec
        return spec

    def generate_json(self, *, system: str, user: str, schema: dict) -> dict:
        n = sum(1 for c in self.calls if c["kind"] == "json")
        self.calls.append({"kind": "json", "system": system, "user": user, "schema": schema})
        if self._json is None:
            raise AssertionError("unexpected generate_json call")
        return self._resolve(self._json, n, system, user, schema)

    def generate_text(self, *, system: str, user: str, max_tokens: int | None = None) -> LLMTextResult:
        n = sum(1 for c in self.calls if c["kind"] == "text")
        self.calls.append({"kind": "text", "system": system, "user": user})
        if self._text is None:
            raise AssertionError("unexpected generate_text call")
        return LLMTextResult(self._resolve(self._text, n, system, user), self.model, 100, 20, 12)

    def last_usage(self) -> dict:
        return {"latency_ms": 12, "prompt_tokens": 100, "completion_tokens": 20, "model": self.model}

    def health(self) -> LLMHealth:
        return LLMHealth(True, True, self.model, True, "ready")


def rag_json(answer: str, cited=(1,), answerable: bool = True) -> dict:
    return {"answerable": answerable, "answer": answer, "cited": list(cited)}


def classify_json(intent: str, scheme_query: str | None = None, q: str | None = None) -> dict:
    return {"intent": intent, "scheme_query": scheme_query, "english_search_query": q}
