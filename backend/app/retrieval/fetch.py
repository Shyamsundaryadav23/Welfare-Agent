"""Fetch a stored official scheme source for evidence indexing.

Only HTTPS URLs already stored against a scheme are eligible. Redirects are rejected
rather than followed so an official URL cannot redirect the backend to an arbitrary host.
Fetching/indexing never changes source or rule review status.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx

from app.retrieval.extract import MAX_BYTES


class SourceFetchError(ValueError):
    pass


# myScheme is the official Government of India scheme-discovery portal. PFRDA is
# the regulator responsible for APY. Other .gov.in/.nic.in hosts are accepted.
_FIXED_OFFICIAL_SUFFIXES = ("myscheme.gov.in", "pfrda.org.in")
_ALLOWED_MEDIA = {
    "application/pdf", "text/html", "application/xhtml+xml", "text/plain",
    "text/markdown", "application/json", "application/octet-stream",
}


@dataclass(frozen=True)
class FetchedSource:
    content: bytes
    media_type: str
    final_url: str
    collected_at: datetime


def _is_allowed_host(host: str) -> bool:
    host = host.rstrip(".").lower()
    if not host or host.replace(".", "").isdigit() or ":" in host:
        return False
    if host.endswith(".gov.in") or host == "gov.in" or host.endswith(".nic.in") or host == "nic.in":
        return True
    return any(host == suffix or host.endswith("." + suffix) for suffix in _FIXED_OFFICIAL_SUFFIXES)


def validate_official_url(url: str) -> None:
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        _ = parts.port  # reject malformed ports
    except ValueError as exc:
        raise SourceFetchError("source URL is malformed") from exc
    if parts.scheme.lower() != "https" or not _is_allowed_host(host):
        raise SourceFetchError("only HTTPS URLs on recognised government/regulator domains can be fetched")
    if parts.username or parts.password:
        raise SourceFetchError("credentials in source URLs are not allowed")
    if parts.fragment:
        # Fragments are not sent to the server; they are harmless but not useful as source identity.
        return


def fetch_official_source(url: str, *, timeout_seconds: float = 20.0,
                          client: httpx.Client | None = None) -> FetchedSource:
    """Download one stored official URL with strict host, redirect and size limits."""
    validate_official_url(url)
    owns_client = client is None
    http = client or httpx.Client(timeout=httpx.Timeout(timeout_seconds), follow_redirects=False,
                                  trust_env=False, headers={"User-Agent": "WelfareAccessResearchPrototype/1.0"})
    try:
        with http.stream("GET", url, headers={"Accept": "text/html,application/pdf,text/plain;q=0.9,*/*;q=0.1"}) as response:
            if 300 <= response.status_code < 400:
                raise SourceFetchError("source redirected; update the stored URL to its official HTTPS destination")
            if response.status_code >= 400:
                raise SourceFetchError(f"official source returned HTTP {response.status_code}")
            media = response.headers.get("content-type", "application/octet-stream").split(";", 1)[0].strip().lower()
            if media not in _ALLOWED_MEDIA:
                raise SourceFetchError(f"unsupported source content type: {media or 'unknown'}")
            declared = response.headers.get("content-length")
            if declared:
                try:
                    if int(declared) > MAX_BYTES:
                        raise SourceFetchError("source document exceeds the 5 MB limit")
                except ValueError:
                    pass
            chunks: list[bytes] = []
            total = 0
            for chunk in response.iter_bytes():
                total += len(chunk)
                if total > MAX_BYTES:
                    raise SourceFetchError("source document exceeds the 5 MB limit")
                chunks.append(chunk)
            body = b"".join(chunks)
            if not body:
                raise SourceFetchError("official source returned an empty document")
            # Treat an octet-stream response as PDF only when the signature proves it.
            if body.startswith(b"%PDF-"):
                media = "application/pdf"
            elif media == "application/octet-stream":
                raise SourceFetchError("binary source is not a recognised PDF")
            return FetchedSource(body, media, str(response.url), datetime.now(timezone.utc))
    except SourceFetchError:
        raise
    except httpx.HTTPError as exc:
        raise SourceFetchError(f"could not fetch official source: {type(exc).__name__}") from exc
    finally:
        if owns_client:
            http.close()
