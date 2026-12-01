"""Scheme-query expansion for the catalogue-backed welfare assistant.

This helper generates bounded, scheme-scoped retrieval phrases from the citizen's
original wording and every detected topic. It never chooses a scheme, writes data,
or generates an answer.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

from app.chat.intents import TOPIC_QUERY, TOPIC_QUERY_VARIANTS, topics_of

_MAX_QUERY_CHARS = 180
_MAX_CANDIDATES = 18


def _clean_query(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    value = re.sub(r"https?://\S+", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"[\x00-\x1f\x7f]", " ", value)
    value = re.sub(r"[<>`{}\[\]]", " ", value)
    value = re.sub(r"\s+", " ", value).strip(" .,:;|-")
    if len(value) < 3:
        return None
    return value[:_MAX_QUERY_CHARS]


def sanitize_expanded_queries(queries: Iterable[object] | None) -> list[str]:
    """Sanitize optional LLM query rewrites. These are search strings only, never tool calls."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in queries or []:
        cleaned = _clean_query(raw)
        if not cleaned:
            continue
        key = cleaned.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(cleaned)
        if len(out) >= 3:
            break
    return out


def scheme_query_plan(
    name: str | None,
    message: str,
    search_query: str | None = None,
    topics: list[str] | tuple[str, ...] | None = None,
    compare: bool = False,
) -> list[tuple[str, str | None]]:
    """Build scheme-scoped candidates while distributing queries across every requested facet.

    Base user wording stays first. Topic expansions are interleaved round-robin so a long
    benefits variant list cannot consume the query budget before documents/application facets.
    """
    resolved_topics = list(dict.fromkeys(topics or topics_of(message)))
    bases: list[tuple[str, str | None]] = []
    if search_query:
        bases.append((search_query, resolved_topics[0] if len(resolved_topics) == 1 else None))
    bases.append((message, resolved_topics[0] if len(resolved_topics) == 1 else None))
    if name:
        bases.append((f"{name} {message}", None))
    if compare and name:
        bases.append((f"compare {name} {message}", None))

    topic_buckets: list[list[tuple[str, str | None]]] = []
    for topic in resolved_topics:
        generic = TOPIC_QUERY.get(topic)
        variants = list(TOPIC_QUERY_VARIANTS.get(topic, ()))
        candidates: list[tuple[str, str | None]] = []
        if generic:
            candidates.append((f"{name} {generic}" if name else generic, topic))
        candidates.extend((f"{name} {variant}" if name else variant, topic) for variant in variants)
        topic_buckets.append(candidates)

    ordered = list(bases)
    max_depth = max((len(bucket) for bucket in topic_buckets), default=0)
    for depth in range(max_depth):
        for bucket in topic_buckets:
            if depth < len(bucket):
                ordered.append(bucket[depth])
                if len(ordered) >= _MAX_CANDIDATES:
                    break
        if len(ordered) >= _MAX_CANDIDATES:
            break

    out: list[tuple[str, str | None]] = []
    seen: set[tuple[str, str | None]] = set()
    for raw, topic in ordered:
        cleaned = _clean_query(raw)
        if not cleaned:
            continue
        key = (cleaned.casefold(), topic)
        if key in seen:
            continue
        seen.add(key)
        out.append((cleaned, topic))
        if len(out) >= _MAX_CANDIDATES:
            break
    return out


def scheme_query_candidates(
    name: str | None,
    message: str,
    search_query: str | None,
    topic: str | None,
    compare: bool,
) -> list[str]:
    """Backward-compatible flat candidate list for older callers."""
    topics = [topic] if topic else topics_of(message)
    return [query for query, _ in scheme_query_plan(name, message, search_query, topics, compare)]
