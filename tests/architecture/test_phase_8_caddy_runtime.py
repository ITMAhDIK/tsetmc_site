"""Live Caddy routing tests for the production microservice edge configuration."""
from __future__ import annotations

import json
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.mark.skipif(shutil.which("docker") is None, reason="Docker is required for live Caddy proxy integration")
def test_production_caddy_routes_each_superadmin_domain_to_its_real_upstream():
    """Run the checked-in Caddyfile with named local upstreams and verify HTTP routing."""
    services = ("identity", "commerce", "crm", "analytics", "notification", "saas")
    servers = {}
    threads = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.server.seen_paths.append(self.path)
            payload = json.dumps({
                "service": self.server.service_name,
                "path": self.path,
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            return

    try:
        ports = {}
        for service in services:
            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            server.service_name = service
            server.seen_paths = []
            servers[service] = server
            ports[service] = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            threads.append(thread)

        edge_port = _free_port()
        source = (ROOT / "Caddyfile.saas").read_text(encoding="utf-8")
        config = source.replace("{$SAAS_DOMAIN}", f":{edge_port}", 1)
        for service in services:
            config = config.replace(
                f"{service}-api:8000", f"127.0.0.1:{ports[service]}"
            )

        with tempfile.TemporaryDirectory(prefix="phase8-caddy-") as directory:
            config_path = Path(directory) / "Caddyfile"
            config_path.write_text(config, encoding="utf-8")
            command = [
                "docker", "run", "--rm", "--network", "host",
                "-v", f"{config_path}:/etc/caddy/Caddyfile:ro",
                "caddy:2.9-alpine", "caddy", "run",
                "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile",
            ]
            process = subprocess.Popen(
                command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            try:
                base = f"http://127.0.0.1:{edge_port}"
                ready = False
                for _ in range(60):
                    if process.poll() is not None:
                        pytest.fail("Caddy exited before accepting requests")
                    try:
                        with urlopen(base + "/api/v1/auth/health", timeout=1) as response:
                            ready = response.status == 200
                        if ready:
                            break
                    except Exception:
                        time.sleep(0.25)
                assert ready, "Caddy did not become ready"

                expected = (
                    ("/api/v1/auth/health", "identity", "/auth/health"),
                    ("/api/v1/analytics/admin/overview", "analytics", "/analytics/admin/overview"),
                    ("/api/v1/admin/withdrawals", "commerce", "/admin/withdrawals"),
                    ("/api/v1/support/manage/tickets", "crm", "/support/manage/tickets"),
                    ("/api/v1/notifications", "notification", "/notifications"),
                    ("/api/v1/admin/users", "saas", "/admin/users"),
                )
                for path, owner, upstream_path in expected:
                    with urlopen(base + path, timeout=3) as response:
                        payload = json.loads(response.read())
                    assert payload == {"service": owner, "path": upstream_path}

                # Private Identity routes and OpenAPI/docs must never reach an upstream.
                for path in (
                    "/api/v1/internal/admin/users",
                    "/api/v1/notifications/internal/dispatch",
                    "/openapi.json",
                    "/docs",
                ):
                    try:
                        urlopen(base + path, timeout=3)
                    except HTTPError as error:
                        assert error.code == 404
                    else:
                        pytest.fail(f"private edge path unexpectedly succeeded: {path}")
                assert all(
                    not any("internal" in path for path in server.seen_paths)
                    for server in servers.values()
                )
            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
    finally:
        for server in servers.values():
            server.shutdown()
            server.server_close()
        for thread in threads:
            thread.join(timeout=2)
