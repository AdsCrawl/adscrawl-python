import asyncio
import json
import os
import socket
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from adscrawl import (
    AdsCrawl,
    AsyncAdsCrawl,
    AdsCrawlAPIError,
    AdsCrawlConnectionError,
    AdsCrawlResponseError,
    AdsCrawlTimeoutError,
)


PNG = b"\x89PNG\r\n\x1a\nmock"
SESSION = {
    "sessionId": "session-1",
    "expiresAt": "2026-09-20T10:00:00Z",
    "cdpBaseUrl": "https://api.adscrawl.net/cdp/sessions/session-1?token=data-secret",
}
PROFILE = {
    "id": "browser-1",
    "source": "manual",
    "deleteOnStop": False,
    "remark": "",
    "browserSettings": {},
    "proxyDisplayIp": None,
    "proxyDisplayRegion": None,
    "lastOpenedAt": None,
    "updatedAt": "2026-09-20T10:00:00Z",
    "runtime": {"status": "stopped"},
}


class Response:
    def __init__(self, body=b"", status=200, headers=None):
        self.body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.status = status
        self.headers = headers or {}
        self.closed = False

    def read(self, size=-1):
        return self.body if size < 0 else self.body[:size]

    def getcode(self):
        return self.status

    def close(self):
        self.closed = True


class Transport:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, request, timeout):
        self.calls.append((request, timeout))
        result = self.responses.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result


def body(call):
    request, _ = call
    return json.loads(request.data) if request.data else None


def headers(call):
    return {key.lower(): value for key, value in call[0].header_items()}


class ClientTests(unittest.TestCase):
    def client(self, *responses, **options):
        transport = Transport(*responses)
        return AdsCrawl(api_key="test-key", transport=transport, **options), transport

    def test_configuration_and_environment(self):
        with patch.dict(os.environ, {"ADSCRAWL_API_KEY": " env-key ", "ADSCRAWL_BASE_URL": "https://api.example.test/"}, clear=True):
            client = AdsCrawl(transport=Transport(Response("ok")))
            self.assertEqual(client._api_key, "env-key")
            self.assertEqual(client._base_url, "https://api.example.test")
        with self.assertRaises(TypeError):
            AdsCrawl(api_key="")
        with self.assertRaises(TypeError):
            AdsCrawl(api_key="key\nheader")
        with self.assertRaises(TypeError):
            AdsCrawl(api_key="key", base_url="https://user:pass@example.com?q=1")
        with self.assertRaises(TypeError):
            AdsCrawl(api_key="key", timeout_ms=0)

    def test_markdown_sends_expected_request(self):
        client, transport = self.client(Response(b"# AdsCrawl"))
        self.assertEqual(client.markdown({"url": "https://www.adscrawl.net"}), "# AdsCrawl")
        request, timeout = transport.calls[0]
        self.assertEqual(request.full_url, "https://api.adscrawl.net/html")
        self.assertEqual(request.method, "POST")
        self.assertEqual(body(transport.calls[0])["contentMode"], "markdown")
        self.assertEqual(headers(transport.calls[0])["x-api-key"], "test-key")
        self.assertEqual(timeout, 160)

    def test_standard_library_transport_and_redirect_policy(self):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("content-length", "0"))
                seen.append((self.path, self.headers.get("x-api-key"), json.loads(self.rfile.read(length))))
                if seen[-1][2]["url"].endswith("/redirect"):
                    self.send_response(302)
                    self.send_header("Location", "/unexpected")
                    self.end_headers()
                    return
                payload = b"# local transport"
                self.send_response(200)
                self.send_header("Content-Type", "text/markdown")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *_args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            client = AdsCrawl(api_key="local-key", base_url=f"http://127.0.0.1:{server.server_port}")
            self.assertEqual(client.markdown({"url": "https://www.adscrawl.net"}), "# local transport")
            self.assertEqual(seen[0][1], "local-key")
            with self.assertRaises(AdsCrawlAPIError) as caught:
                client.markdown({"url": "https://www.adscrawl.net/redirect"})
            self.assertEqual(caught.exception.status, 302)
            self.assertEqual(len(seen), 2)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_article_and_empty_content_validation(self):
        article = {"title": "AdsCrawl", "content": "<p>x</p>", "textContent": "x", "length": 1}
        client, _ = self.client(Response(article))
        self.assertEqual(client.article({"url": "https://www.adscrawl.net"})["title"], "AdsCrawl")
        with self.assertRaises(AdsCrawlResponseError):
            self.client(Response(b"   "))[0].html({"url": "https://www.adscrawl.net"})
        with self.assertRaises(AdsCrawlResponseError):
            self.client(Response([]))[0].article({"url": "https://www.adscrawl.net"})

    def test_screenshot_requires_png(self):
        self.assertEqual(self.client(Response({"screenshot": "https://images.example/page.png"}), Response(PNG))[0].screenshot({"url": "https://www.adscrawl.net"}), PNG)
        with self.assertRaises(AdsCrawlResponseError):
            self.client(Response({"screenshot": "https://images.example/page.png"}), Response(b"jpeg"))[0].screenshot({"url": "https://www.adscrawl.net"})

    def test_routing_validation(self):
        client, transport = self.client(Response("unused"))
        with self.assertRaises(TypeError):
            client.markdown({"url": "https://example.com", "proxy": {}, "countryCode": "US"})
        with self.assertRaises(TypeError):
            client.cdp.create({"browserSettings": {"proxy": {}, "countryCode": "US"}})
        self.assertEqual(transport.calls, [])

    def test_api_error_preserves_metadata_and_redacts_secrets(self):
        response = Response(
            {
                "error": "bad test-key password-secret",
                "code": "BAD_REQUEST",
                "id": "browser-1",
                "password": "password-secret",
                "url": "https://x.test/?token=token-secret",
            },
            400,
            {"X-Trace-Id": "trace-test-key", "X-Request-Id": "request-1"},
        )
        client, _ = self.client(response)
        with self.assertRaises(AdsCrawlAPIError) as caught:
            client.html({
                "url": "https://example.com", "proxy": {"server": "http://proxy.test:8080", "username": "user-secret", "password": "password-secret"}
            })
        error = caught.exception
        self.assertEqual(error.status, 400)
        self.assertEqual(error.code, "BAD_REQUEST")
        self.assertEqual(error.id, "browser-1")
        self.assertNotIn("test-key", str(error.body))
        self.assertNotIn("password-secret", str(error.body))
        self.assertEqual(error.trace_id, "trace-[REDACTED]")

    def test_network_and_timeout_errors(self):
        with self.assertRaises(AdsCrawlTimeoutError) as caught:
            self.client(socket.timeout())[0].markdown({"url": "https://example.com"}, timeout_ms=1234)
        self.assertEqual(caught.exception.timeout_ms, 1234)
        with self.assertRaises(AdsCrawlConnectionError):
            self.client(OSError("network leaked detail"))[0].markdown({"url": "https://example.com"})

    def test_cdp_lifecycle_and_encoded_ids(self):
        client, transport = self.client(Response(SESSION), Response({"ok": True, "data": [SESSION]}), Response({"ok": True}))
        self.assertEqual(client.cdp.create(), SESSION)
        self.assertEqual(client.cdp.list()["data"], [SESSION])
        client.cdp.close("session/1")
        self.assertTrue(transport.calls[2][0].full_url.endswith("session%2F1"))
        with self.assertRaises(TypeError):
            client.cdp.close("..")

    def test_cdp_discovery_uses_data_token_without_api_key(self):
        payload = {"Browser": "Chrome/136", "webSocketDebuggerUrl": "wss://example.test/devtools"}
        client, transport = self.client(Response(payload))
        self.assertEqual(client.cdp.get_version(SESSION), payload)
        self.assertNotIn("x-api-key", headers(transport.calls[0]))
        self.assertIn("token=data-secret", transport.calls[0][0].full_url)
        with self.assertRaises(TypeError):
            client.cdp.get_version({**SESSION, "cdpBaseUrl": "https://other.test/x?token=x"})

    def test_spa_endpoints_validate_shapes(self):
        extraction = {"mode": "extract", "page": {"url": "https://example.com", "title": "Page"}, "data": {"x": 1}, "missingFields": []}
        inspection = {"mode": "inspect", "page": extraction["page"], "candidates": {"dom": {}, "network": []}, "suggestedPlan": {"fields": {}, "schema": {}}}
        client, transport = self.client(Response({"templates": []}), Response(extraction), Response(inspection))
        self.assertEqual(client.spa.templates(), {"templates": []})
        self.assertEqual(client.spa.extract({"url": "https://example.com"}), extraction)
        self.assertEqual(body(transport.calls[1])["mode"], "extract")
        self.assertEqual(client.spa.inspect({"url": "https://example.com"}), inspection)

    def test_cloud_browser_endpoints(self):
        listing = {"ok": True, "data": [PROFILE], "pagination": {"page": 2}, "limit": 20, "runningLimit": 1, "runningCount": 0}
        running = {"ok": True, "runtime": {"status": "running"}}
        launched = {"ok": True, "id": "browser-1", "source": "launch", "deleteOnStop": False, "runtime": {"status": "running"}}
        client, transport = self.client(Response(listing), Response({"ok": True, "id": "browser-1"}), Response(PROFILE), Response(running), Response(running), Response(launched))
        self.assertEqual(client.cloud_browsers.list({"page": 2, "pageSize": 10}), listing)
        self.assertTrue(transport.calls[0][0].full_url.endswith("?page=2&pageSize=10"))
        self.assertEqual(client.cloud_browsers.create()["id"], "browser-1")
        self.assertEqual(client.cloud_browsers.get("browser-1"), PROFILE)
        proxy = {"server": "http://proxy.test:8080"}
        client.cloud_browsers.start("browser-1")
        client.cloud_browsers.stop("browser-1")
        self.assertEqual(transport.calls[-1][1], 160)
        self.assertIs(client.cloudBrowsers, client.cloud_browsers)

    def test_cloud_rejects_legacy_start_overrides_and_launch_without_sending_request(self):
        client, transport = self.client(Response({}))
        with self.assertRaises(TypeError):
            client.cloud_browsers.start("browser-1", {"proxy": {}})
        with self.assertRaises(TypeError):
            client.cloud_browsers.launch({})
        self.assertEqual(transport.calls, [])
    def test_new_json_formats_and_screenshot_download_contract(self):
        extracted = {"products": [{"name": "Example", "price": 10}]}
        envelope = {"json": extracted, "markdown": "# Example"}
        client, transport = self.client(Response(extracted), Response(envelope), Response({"screenshot": "https://images.example/page.png"}), Response(PNG))
        self.assertEqual(client.json({"url": "https://example.com"}), extracted)
        formats = ["markdown", {"type": "json", "prompt": "Extract products", "schema": {"type": "object"}}]
        self.assertEqual(client.capture({"url": "https://example.com", "formats": formats}), envelope)
        self.assertNotIn("contentMode", body(transport.calls[1]))
        self.assertEqual(client.screenshot({"url": "https://example.com"}), PNG)
        self.assertNotIn("x-api-key", headers(transport.calls[3]))
        with self.assertRaises(TypeError):
            client.html({"url": "https://example.com", "contentMode": "json", "formats": formats})

    def test_invalid_screenshot_url_and_bounded_download(self):
        for url in ["http://images.example/x", "https://user:pass@images.example/x", "file:///tmp/x"]:
            client, transport = self.client(Response({"screenshot": url}))
            with self.assertRaises(AdsCrawlResponseError):
                client.screenshot({"url": "https://example.com"})
            self.assertEqual(len(transport.calls), 1)
        response = Response(PNG + b"x" * (8 * 1024 * 1024))
        client, _ = self.client(Response({"screenshot": "https://images.example/x"}), response)
        with self.assertRaises(AdsCrawlResponseError):
            client.screenshot({"url": "https://example.com"})
        self.assertTrue(response.closed)

    def test_cloud_summary_filters_empty_start_and_file_operations(self):
        summary = {"id": "p", "remark": "", "updatedAt": "", "lastOpenedAt": None, "runtime": {"status": "stopped"}}
        listing = {"ok": True, "data": [summary], "pagination": {}, "limit": 10, "runningLimit": 2, "runningCount": 0}
        running = {"ok": True, "runtime": {"status": "running", "cdpBaseUrl": None}, "cdpErrorCode": "CLOUD_CDP_UNAVAILABLE"}
        lease = {"cdpToken": "cdp-secret", "connectionId": "a" * 32, "leaseId": "b" * 32}
        client, transport = self.client(Response(listing), Response(summary), Response(running), Response({"ok": True}), Response({"ok": True}), Response({"ok": True, "webSocketDebuggerUrl": "wss://example/cdp"}), Response({"fileId": "f", "name": "report Q3.pdf", "size": 0}), Response({"downloads": []}), Response(b"download"), Response({"ok": True, "runtime": {"status": "stopping"}}, 202))
        self.assertEqual(client.cloud_browsers.list({"id": ["a", "b"], "remark": "A B", "status": "stopped", "region": "US"}), listing)
        self.assertIn("id=a&id=b", transport.calls[0][0].full_url)
        self.assertIn("remark=A+B", transport.calls[0][0].full_url)
        self.assertEqual(client.cloud_browsers.get("p"), summary)
        self.assertEqual(client.cloud_browsers.start("p"), running)
        self.assertEqual(body(transport.calls[2]), {})
        client.cloud_browsers.update("p", {"browserSettings": {"countryCode": "US"}, "accounts": []})
        client.cloud_browsers.delete("p")
        client.cloud_browsers.cdp_endpoint("p", "s")
        client.cloud_browsers.upload_file("p", "s", lease, "report Q3.pdf", b"")
        client.cloud_browsers.list_downloads("p", "s", lease)
        self.assertEqual(client.cloud_browsers.download_file("p", "s", "f/1", lease), b"download")
        self.assertEqual(headers(transport.calls[6])["content-length"], "0")
        self.assertEqual(headers(transport.calls[6])["x-cloud-file-name"], "report%20Q3.pdf")
        self.assertEqual(headers(transport.calls[7])["x-cloud-cdp-lease"], lease["leaseId"])
        self.assertEqual(client.cloud_browsers.stop("p")["runtime"]["status"], "stopping")
        with self.assertRaises(TypeError):
            client.cloud_browsers.upload_file("p", "s", lease, "../file", b"")

    def test_similar_sites_preserves_twenty_results(self):
        result = {"target": {}, "candidates": [{"url": "https://github.com/AdsCrawl/skills?tab=readme#install", "score": 85}] * 20}
        client, _ = self.client(Response(result))
        self.assertEqual(client.similar_sites({"url": "https://example.com", "limit": 20}), result)
        with self.assertRaises(TypeError):
            client.similar_sites({"url": "https://example.com", "limit": 21})


class AsyncClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_async_client_and_namespaces(self):
        transport = Transport(Response(b"# async"), Response(SESSION), Response({"ok": True}))
        async with AsyncAdsCrawl(api_key="test-key", transport=transport) as client:
            self.assertEqual(await client.markdown({"url": "https://www.adscrawl.net"}), "# async")
            session = await client.cdp.create()
            self.assertEqual(session, SESSION)
            self.assertEqual(await client.cdp.close(session["sessionId"]), {"ok": True})
            self.assertIs(client.cloudBrowsers, client.cloud_browsers)
    async def test_async_new_contracts(self):
        lease = {"cdpToken": "secret", "connectionId": "a" * 32, "leaseId": "b" * 32}
        transport = Transport(Response({"items": []}), Response({"markdown": "# Page"}), Response({"screenshot": "https://images.example/x"}), Response(PNG), Response({"ok": True, "runtime": {"status": "running", "cdpBaseUrl": None}}), Response({"downloads": []}))
        client = AsyncAdsCrawl(api_key="test-key", transport=transport)
        self.assertEqual(await client.json({"url": "https://example.com"}), {"items": []})
        self.assertEqual(await client.capture({"url": "https://example.com", "formats": ["markdown"]}), {"markdown": "# Page"})
        self.assertEqual(await client.screenshot({"url": "https://example.com"}), PNG)
        self.assertIsNone((await client.cloud_browsers.start("p"))["runtime"]["cdpBaseUrl"])
        self.assertEqual(await client.cloud_browsers.list_downloads("p", "s", lease), {"downloads": []})


if __name__ == "__main__":
    unittest.main()
