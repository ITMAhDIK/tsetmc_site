"""Security regression tests for trusted service HTTP calls."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from urllib.error import HTTPError
from urllib.request import Request

import pytest

from shared_security.internal_http import (
    NoRedirectHandler,
    service_urlopen,
    validate_internal_service_base_url,
)


@pytest.mark.parametrize(
    "value",
    [
        "",
        "file:///etc/passwd",
        "ftp://identity.internal",
        "http://user:secret@identity.internal",
        "http://identity.internal/path",
        "http://identity.internal/?token=secret",
        "http://identity.internal/#fragment",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "http://169.254.169.254",
        "http://metadata.google.internal",
    ],
)
def test_internal_service_base_url_rejects_unsafe_targets(value):
    with pytest.raises(ValueError):
        validate_internal_service_base_url(value)


def test_internal_service_base_url_accepts_service_dns_name():
    assert validate_internal_service_base_url("http://identity-api:8000/") == "http://identity-api:8000"


def test_service_http_client_does_not_follow_redirects_or_forward_credentials():
    redirected = Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/start":
                self.send_response(302)
                self.send_header("Location", "/capture")
                self.end_headers()
            else:
                redirected.set()
                self.send_response(200)
                self.end_headers()

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = Request(
            f"http://127.0.0.1:{server.server_port}/start",
            headers={"X-Identity-Service-Token": "must-not-leak"},
        )
        # The helper rejects loopback URLs by policy; exercise the redirect
        # handler directly using the local server's response contract.
        handler = NoRedirectHandler()
        assert handler.redirect_request(
            request, None, 302, "Found", {"Location": "/capture"},
            f"http://127.0.0.1:{server.server_port}/capture",
        ) is None
        with pytest.raises(HTTPError) as response:
            service_urlopen(
                Request(f"http://127.0.0.1:{server.server_port}/start"),
                timeout=2,
            )
        assert response.value.code == 302
        assert not redirected.is_set()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
