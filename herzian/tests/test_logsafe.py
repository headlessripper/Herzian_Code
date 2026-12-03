"""API keys never reach the log, however they travel (query string, header, bare)."""
import logging

from herzian.logsafe import Redact, install, redact


def test_keys_in_urls_and_headers_are_redacted():
    fake = "AIza" + "x" * 35
    out = redact(f"HTTP Request: POST https://g.example/v1/models/m:generate?key={fake}&alt=sse \"HTTP/1.1 200 OK\"")
    assert fake not in out and "key=[redacted]&alt=sse" in out
    assert "abcdef" not in redact("Authorization: Bearer abcdef123456")
    assert "sk-proj-" in redact("using sk-proj-" + "a" * 40) and "a" * 40 not in redact("using sk-proj-" + "a" * 40)


def test_the_filter_rewrites_records_and_httpx_is_quiet(caplog):
    install()
    assert logging.getLogger("httpx").level == logging.WARNING
    rec = logging.LogRecord("x", logging.INFO, __file__, 1, "GET %s", ("https://h/?api_key=secret123",), None)
    Redact().filter(rec)
    assert "secret123" not in rec.getMessage()
