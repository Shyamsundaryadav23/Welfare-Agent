import httpx
import pytest

from app.retrieval.fetch import SourceFetchError, fetch_official_source, validate_official_url


def _client(status=200, body=b"<html><body><h1>Atal Pension Yojana</h1><p>Age 18 to 40.</p></body></html>",
            content_type="text/html", headers=None):
    def handler(request):
        h = {"content-type": content_type, **(headers or {})}
        return httpx.Response(status, headers=h, content=body, request=request)
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)


def test_accepts_official_https_hosts_and_rejects_untrusted_urls():
    validate_official_url("https://www.myscheme.gov.in/schemes/apy")
    validate_official_url("https://www.pfrda.org.in/w/faqs/atal-pension-yojana")
    for url in ("http://www.myscheme.gov.in/x", "https://example.com/x", "https://127.0.0.1/x",
                "https://user:pass@pfrda.org.in/x"):
        with pytest.raises(SourceFetchError):
            validate_official_url(url)


def test_fetches_html_and_records_utc_collection_time():
    with _client() as c:
        got = fetch_official_source("https://www.myscheme.gov.in/schemes/apy", client=c)
    assert b"Atal Pension Yojana" in got.content
    assert got.media_type == "text/html"
    assert got.final_url == "https://www.myscheme.gov.in/schemes/apy"
    assert got.collected_at.tzinfo is not None


def test_sniffs_pdf_even_when_server_sends_octet_stream():
    with _client(body=b"%PDF-1.4 test", content_type="application/octet-stream") as c:
        got = fetch_official_source("https://www.pfrda.org.in/report.pdf", client=c)
    assert got.media_type == "application/pdf"


def test_rejects_redirects_instead_of_following_them():
    with _client(status=302, headers={"location": "http://127.0.0.1/admin"}) as c:
        with pytest.raises(SourceFetchError, match="redirected"):
            fetch_official_source("https://www.pfrda.org.in/redirect", client=c)


def test_rejects_oversized_and_unsupported_responses():
    with _client(body=b"x", content_type="image/png") as c:
        with pytest.raises(SourceFetchError, match="unsupported"):
            fetch_official_source("https://www.myscheme.gov.in/image", client=c)
    with _client(body=b"%PDF-1.4" + b"x" * (5 * 1024 * 1024), content_type="application/pdf") as c:
        with pytest.raises(SourceFetchError, match="5 MB"):
            fetch_official_source("https://www.pfrda.org.in/large.pdf", client=c)
