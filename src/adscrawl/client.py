"""Synchronous and asynchronous AdsCrawl clients."""

from __future__ import annotations

import asyncio
import json
import os
import re
import socket
from typing import Any, Callable, Mapping, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .errors import (
    AdsCrawlAPIError,
    AdsCrawlConnectionError,
    AdsCrawlResponseError,
    AdsCrawlTimeoutError,
    collect_secrets,
    redact,
)

_MAX_TIMEOUT_MS = 2_147_483_647
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_RUNTIME_STATUSES = {"starting", "running", "stopping", "stopped"}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req: Request, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


def _default_open(request: Request, timeout: float) -> Any:
    return build_opener(_NoRedirect()).open(request, timeout=timeout)


def _timeout(value: Optional[int], default: int) -> int:
    selected = default if value is None else value
    if isinstance(selected, bool) or not isinstance(selected, int) or selected <= 0 or selected > _MAX_TIMEOUT_MS:
        raise TypeError("timeout_ms must be a positive integer no greater than 2147483647.")
    return selected


def _resource_id(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or value in {".", ".."}:
        raise TypeError("A non-empty resource id is required.")
    return quote(value, safe="")


def _is_record(value: Any) -> bool:
    return isinstance(value, dict)


def _ok(value: Any) -> bool:
    return _is_record(value) and value.get("ok") is True


def _runtime(value: Any) -> bool:
    return _is_record(value) and value.get("status") in _RUNTIME_STATUSES


def _session(value: Any) -> bool:
    return (
        _is_record(value)
        and isinstance(value.get("sessionId"), str)
        and isinstance(value.get("expiresAt"), str)
        and isinstance(value.get("cdpBaseUrl"), str)
    )


def _cloud(value: Any) -> bool:
    return (
        _is_record(value)
        and isinstance(value.get("id"), str)
        and _runtime(value.get("runtime"))
    )


def _page(value: Any) -> bool:
    return _is_record(value) and isinstance(value.get("url"), str) and isinstance(value.get("title"), str)


def _validate_routing(value: Any) -> None:
    if not _is_record(value):
        return
    if "proxy" in value and "countryCode" in value:
        raise TypeError("proxy and countryCode cannot be combined.")
    browser_settings = value.get("browserSettings")
    if _is_record(browser_settings):
        _validate_routing(browser_settings)


def _headers_dict(headers: Any) -> dict[str, str]:
    result: dict[str, str] = {}
    if headers is None:
        return result
    items = headers.items() if hasattr(headers, "items") else []
    for key, value in items:
        result[str(key).lower()] = str(value)
    return result


class AdsCrawl:
    """Synchronous AdsCrawl API client.

    Request dictionaries use the API's camelCase keys, matching the TypeScript
    SDK. Requests are never retried automatically.
    """

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout_ms: Optional[int] = None,
        transport: Optional[Callable[[Request, float], Any]] = None,
    ) -> None:
        selected_key = api_key if api_key is not None else os.getenv("ADSCRAWL_API_KEY")
        if not isinstance(selected_key, str) or not selected_key.strip():
            raise TypeError("Set ADSCRAWL_API_KEY or pass api_key to AdsCrawl.")
        if "\r" in selected_key or "\n" in selected_key:
            raise TypeError("api_key must not contain line breaks.")
        self._api_key = selected_key.strip()

        selected_url = (
            base_url
            or os.getenv("ADSCRAWL_BASE_URL")
            or os.getenv("ADSCRAWL_API_URL")
            or "https://api.adscrawl.net"
        )
        parsed = urlsplit(selected_url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise TypeError("base_url must be an HTTP(S) URL without credentials, query, or fragment.")
        self._base_url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), "", ""))
        self._timeout_ms = _timeout(timeout_ms, 160_000)
        self._transport = transport or _default_open

        self.spa = _Spa(self)
        self.cdp = _Cdp(self)
        self.cloud_browsers = _CloudBrowsers(self)
        self.cloudBrowsers = self.cloud_browsers

    def html(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> Any:
        if "formats" in params and "contentMode" in params:
            raise TypeError("formats and contentMode cannot be combined.")
        if params.get("contentMode") == "json" or "formats" in params:
            return self._json("POST", "/html", params, timeout_ms=timeout_ms)
        data = self._request("POST", "/html", params, timeout_ms=timeout_ms)
        text = data.decode("utf-8", errors="replace")
        if not text.strip():
            raise AdsCrawlResponseError("AdsCrawl returned empty page content.")
        return text

    def markdown(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> str:
        body = dict(params)
        body["contentMode"] = "markdown"
        return self.html(body, timeout_ms=timeout_ms)

    def capture(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        if not params.get("formats"):
            raise TypeError("capture requires a nonempty formats list.")
        return self.html(params, timeout_ms=timeout_ms)

    def json(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return self.html({**params, "contentMode": "json"}, timeout_ms=timeout_ms)

    def article(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        """Deprecated alias for json(); no fixed article schema is guaranteed."""
        return self.json(params, timeout_ms=timeout_ms)

    def screenshot_url(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return self._json("POST", "/screenshot", params, timeout_ms=timeout_ms,
                          guard=lambda value: _is_record(value) and isinstance(value.get("screenshot"), str))

    def screenshot(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> bytes:
        url = self.screenshot_url(params, timeout_ms=timeout_ms)["screenshot"]
        try:
            parsed = urlsplit(url)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError()
        except ValueError:
            raise AdsCrawlResponseError("Invalid screenshot URL.") from None
        data = self._request("GET", "", None, timeout_ms=timeout_ms, authenticate=False,
                             absolute_url=url, additional_secrets=[url], max_bytes=8 * 1024 * 1024)
        if not data.startswith(_PNG_SIGNATURE):
            raise AdsCrawlResponseError("AdsCrawl returned an invalid PNG screenshot.")
        return data

    def similar_sites(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        limit = params.get("limit", 10)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 20:
            raise TypeError("limit must be an integer from 1 to 20.")
        return self._json("POST", "/similar-sites", params, timeout_ms=timeout_ms,
                          guard=lambda v: _is_record(v) and _is_record(v.get("target"))
                          and isinstance(v.get("candidates"), list)
                          and all(_is_record(c) and isinstance(c.get("url"), str) for c in v["candidates"]))

    def _json(
        self,
        method: str,
        path: str,
        body: Optional[Mapping[str, Any]] = None,
        *,
        timeout_ms: Optional[int] = None,
        guard: Callable[[Any], bool] = _is_record,
        authenticate: bool = True,
        secrets: Optional[list[str]] = None,
        **transport_options: Any,
    ) -> Any:
        raw = self._request(
            method,
            path,
            body,
            timeout_ms=timeout_ms,
            authenticate=authenticate,
            additional_secrets=secrets or [],
            **transport_options,
        )
        try:
            value = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AdsCrawlResponseError("AdsCrawl returned invalid JSON.") from exc
        if not guard(value):
            raise AdsCrawlResponseError("AdsCrawl returned an unexpected JSON response shape.")
        return value

    def _request(
        self,
        method: str,
        path: str,
        body: Optional[Mapping[str, Any]],
        *,
        timeout_ms: Optional[int],
        authenticate: bool = True,
        additional_secrets: Optional[list[str]] = None,
        absolute_url: Optional[str] = None,
        extra_headers: Optional[Mapping[str, str]] = None,
        raw_body: Optional[bytes] = None,
        max_bytes: Optional[int] = None,
    ) -> bytes:
        _validate_routing(body)
        selected_timeout = _timeout(timeout_ms, self._timeout_ms)
        headers = {"User-Agent": "adscrawl-python/0.2.0", "Accept": "*/*"}
        if authenticate:
            headers["X-API-Key"] = self._api_key
        encoded: Optional[bytes] = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            encoded = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        headers.update(extra_headers or {})
        if raw_body is not None:
            encoded = raw_body
        request = Request(absolute_url or f"{self._base_url}{path}", data=encoded, headers=headers, method=method)
        secret_values = [self._api_key, *collect_secrets(body), *(additional_secrets or [])]
        response: Any = None
        try:
            response = self._transport(request, selected_timeout / 1000)
            status_value = getattr(response, "status", None)
            status = int(status_value if status_value is not None else response.getcode())
            response_headers = _headers_dict(getattr(response, "headers", None))
            data = response.read(max_bytes + 1) if max_bytes is not None else response.read()
            if max_bytes is not None and len(data) > max_bytes:
                raise AdsCrawlResponseError("Download exceeds size limit.")
            if status < 200 or status >= 300:
                self._raise_api_error(status, data, response_headers, secret_values)
            return data
        except HTTPError as error:
            try:
                data = error.read()
            except Exception:
                data = b""
            self._raise_api_error(error.code, data, _headers_dict(error.headers), secret_values)
            raise AssertionError("unreachable")
        except (socket.timeout, TimeoutError):
            raise AdsCrawlTimeoutError(selected_timeout) from None
        except AdsCrawlAPIError:
            raise
        except URLError as error:
            if isinstance(error.reason, (socket.timeout, TimeoutError)):
                raise AdsCrawlTimeoutError(selected_timeout) from None
            raise AdsCrawlConnectionError() from None
        except (OSError, ValueError):
            raise AdsCrawlConnectionError() from None
        finally:
            if response is not None and hasattr(response, "close"):
                response.close()

    @staticmethod
    def _raise_api_error(status: int, raw: bytes, headers: Mapping[str, str], secrets: list[str]) -> None:
        text = raw.decode("utf-8", errors="replace")
        try:
            value: Any = json.loads(text)
        except json.JSONDecodeError:
            value = text
        safe_headers = {
            name: str(redact(headers[name], secrets))
            for name in ("x-trace-id", "x-request-id")
            if name in headers
        }
        raise AdsCrawlAPIError(status, redact(value, secrets), safe_headers)


class _Spa:
    def __init__(self, client: AdsCrawl) -> None:
        self._client = client

    def templates(self, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return self._client._json(
            "GET",
            "/spa-extract/templates",
            timeout_ms=timeout_ms,
            guard=lambda value: _is_record(value)
            and isinstance(value.get("templates"), list)
            and all(_is_record(item) and isinstance(item.get("id"), str) and isinstance(item.get("name"), str) for item in value["templates"]),
        )

    def extract(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        body = dict(params)
        body["mode"] = "extract"
        return self._client._json(
            "POST",
            "/spa-extract",
            body,
            timeout_ms=timeout_ms,
            guard=lambda value: _is_record(value)
            and value.get("mode") == "extract"
            and _page(value.get("page"))
            and _is_record(value.get("data"))
            and isinstance(value.get("missingFields"), list),
        )

    def inspect(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        body = dict(params)
        body["mode"] = "inspect"
        return self._client._json(
            "POST",
            "/spa-extract",
            body,
            timeout_ms=timeout_ms,
            guard=lambda value: _is_record(value)
            and value.get("mode") == "inspect"
            and _page(value.get("page"))
            and _is_record(value.get("candidates"))
            and _is_record(value.get("suggestedPlan")),
        )


class _Cdp:
    def __init__(self, client: AdsCrawl) -> None:
        self._client = client

    def create(self, params: Optional[Mapping[str, Any]] = None, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return self._client._json("POST", "/cdp/sessions", params or {}, timeout_ms=timeout_ms, guard=_session)

    def list(self, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return self._client._json(
            "GET",
            "/cdp/sessions",
            timeout_ms=timeout_ms,
            guard=lambda value: _ok(value)
            and isinstance(value.get("data"), list)
            and all(_session(item) for item in value["data"]),
        )

    def close(self, session_id: str, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return self._client._json(
            "DELETE", f"/cdp/sessions/{_resource_id(session_id)}", timeout_ms=timeout_ms, guard=_ok
        )

    def get_version(self, session: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        session_id = session.get("sessionId")
        cdp_base_url = session.get("cdpBaseUrl")
        if not isinstance(session_id, str) or not isinstance(cdp_base_url, str):
            raise TypeError("The session must contain sessionId and a valid cdpBaseUrl.")
        parsed = urlsplit(cdp_base_url)
        expected = urlsplit(f"{self._client._base_url}/cdp/sessions/{_resource_id(session_id)}")
        token_values = parse_qs(parsed.query, keep_blank_values=True).get("token", [])
        token = token_values[0] if token_values else None
        if (
            parsed.scheme != expected.scheme
            or parsed.netloc != expected.netloc
            or parsed.path.rstrip("/") != expected.path
            or parsed.username
            or parsed.password
            or not token
        ):
            raise TypeError("cdpBaseUrl must belong to this API origin and session and include a data token.")
        path = f"/cdp/sessions/{_resource_id(session_id)}/json/version?{urlencode({'token': token})}"
        return self._client._json(
            "GET",
            path,
            timeout_ms=timeout_ms,
            authenticate=False,
            secrets=[token],
            guard=lambda value: _is_record(value)
            and isinstance(value.get("webSocketDebuggerUrl"), str)
            and isinstance(value.get("Browser"), str),
        )

    def live_token(self, session_id: str, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        _resource_id(session_id)
        return self._client._json(
            "POST",
            "/cdp/live-token",
            {"sessionId": session_id},
            timeout_ms=timeout_ms,
            guard=lambda value: _ok(value)
            and isinstance(value.get("controlUrl"), str)
            and isinstance(value.get("expiresAt"), (int, float))
            and not isinstance(value.get("expiresAt"), bool),
        )


class _CloudBrowsers:
    def __init__(self, client: AdsCrawl) -> None:
        self._client = client

    def list(self, params: Optional[Mapping[str, Any]] = None, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        query = {}
        for name in ("page", "pageSize", "remark", "status", "region", "id"):
            if params is not None and name in params:
                query[name] = params[name]
        path = f"/cloud-browsers?{urlencode(query, doseq=True)}" if query else "/cloud-browsers"
        return self._client._json(
            "GET",
            path,
            timeout_ms=timeout_ms,
            guard=lambda value: _ok(value)
            and isinstance(value.get("data"), list)
            and all(_cloud(item) for item in value["data"])
            and _is_record(value.get("pagination"))
            and isinstance(value.get("limit"), int)
            and isinstance(value.get("runningLimit"), int)
            and isinstance(value.get("runningCount"), int),
        )

    def create(self, params: Optional[Mapping[str, Any]] = None, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return self._client._json(
            "POST",
            "/cloud-browsers",
            params or {},
            timeout_ms=timeout_ms,
            guard=lambda value: _ok(value) and isinstance(value.get("id"), str),
        )

    def get(self, browser_id: str, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return self._client._json(
            "GET", f"/cloud-browsers/{_resource_id(browser_id)}", timeout_ms=timeout_ms, guard=_cloud
        )

    def update(self, browser_id: str, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return self._client._json("PATCH", f"/cloud-browsers/{_resource_id(browser_id)}", params, timeout_ms=timeout_ms, guard=_ok)

    def delete(self, browser_id: str, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return self._client._json("DELETE", f"/cloud-browsers/{_resource_id(browser_id)}", timeout_ms=timeout_ms, guard=_ok)

    def start(self, browser_id: str, params: Optional[Mapping[str, Any]] = None, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        body = dict(params or {})
        if any(key in body for key in ("proxy", "cookies", "fingerprint")):
            raise TypeError("Save proxy, cookies and fingerprint in browserSettings using create/update before start.")
        return self._client._json("POST", f"/cloud-browsers/{_resource_id(browser_id)}/start", body,
                                 timeout_ms=timeout_ms, guard=lambda v: _ok(v) and _runtime(v.get("runtime")))

    def stop(self, browser_id: str, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return self._client._json(
            "POST",
            f"/cloud-browsers/{_resource_id(browser_id)}/stop",
            timeout_ms=timeout_ms,
            guard=lambda value: _ok(value) and _runtime(value.get("runtime")),
        )

    def launch(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        raise TypeError("Cloud browser launch was removed (CLOUD_BROWSER_LAUNCH_REMOVED). Use create(), then start(id).")

    def cdp_endpoint(self, browser_id: str, session_id: str, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return self._client._json("GET", f"{_file_path(browser_id, session_id)}/cdp-endpoint", timeout_ms=timeout_ms,
                                 guard=lambda v: _ok(v) and isinstance(v.get("webSocketDebuggerUrl"), str))

    def upload_file(self, browser_id: str, session_id: str, lease: Mapping[str, str], name: str, data: bytes,
                    *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        if not 1 <= len(name.encode("utf-8")) <= 240 or name.strip() != name or name in {".", ".."} or re.search(r"[/\\\x00-\x1f\x7f]", name):
            raise TypeError("Invalid upload filename.")
        if not isinstance(data, bytes) or len(data) > 32 * 1024 * 1024:
            raise TypeError("Upload must be bytes, at most 32 MiB.")
        headers = {**_lease_headers(lease), "X-Cloud-File-Name": quote(name, safe=""),
                   "Content-Type": "application/octet-stream", "Content-Length": str(len(data))}
        return self._client._json("POST", f"{_file_path(browser_id, session_id)}/files", timeout_ms=timeout_ms,
                                 extra_headers=headers, raw_body=data, secrets=list(lease.values()),
                                 guard=lambda v: _is_record(v) and isinstance(v.get("fileId"), str) and isinstance(v.get("size"), int))

    def list_downloads(self, browser_id: str, session_id: str, lease: Mapping[str, str], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return self._client._json("GET", f"{_file_path(browser_id, session_id)}/downloads", timeout_ms=timeout_ms,
                                 extra_headers=_lease_headers(lease), secrets=list(lease.values()),
                                 guard=lambda v: _is_record(v) and isinstance(v.get("downloads"), list))

    def download_file(self, browser_id: str, session_id: str, file_id: str, lease: Mapping[str, str], *, timeout_ms: Optional[int] = None) -> bytes:
        return self._client._request("GET", f"{_file_path(browser_id, session_id)}/downloads/{_resource_id(file_id)}/content", None,
                                    timeout_ms=timeout_ms, extra_headers=_lease_headers(lease), additional_secrets=list(lease.values()),
                                    max_bytes=128 * 1024 * 1024)


def _file_path(browser_id: str, session_id: str) -> str:
    return f"/cloud-browsers/{_resource_id(browser_id)}/sessions/{_resource_id(session_id)}"


def _lease_headers(lease: Mapping[str, str]) -> dict[str, str]:
    if not lease.get("cdpToken") or re.search(r"[\r\n]", lease["cdpToken"]) or any(not re.fullmatch(r"[a-f0-9]{32}", lease.get(key, "")) for key in ("connectionId", "leaseId")):
        raise TypeError("Invalid CDP file lease.")
    return {"X-Cloud-CDP-Token": lease["cdpToken"], "X-Cloud-CDP-Connection": lease["connectionId"], "X-Cloud-CDP-Lease": lease["leaseId"]}


class AsyncAdsCrawl:
    """Async facade with the same behavior as :class:`AdsCrawl`.

    Standard-library HTTP work runs in worker threads, so cancelling a coroutine
    does not prove that remote browser work stopped.
    """

    def __init__(self, **options: Any) -> None:
        self._sync = AdsCrawl(**options)
        self.spa = _AsyncSpa(self._sync.spa)
        self.cdp = _AsyncCdp(self._sync.cdp)
        self.cloud_browsers = _AsyncCloudBrowsers(self._sync.cloud_browsers)
        self.cloudBrowsers = self.cloud_browsers

    async def __aenter__(self) -> "AsyncAdsCrawl":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        return None

    async def html(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> Any:
        return await asyncio.to_thread(self._sync.html, params, timeout_ms=timeout_ms)

    async def markdown(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> str:
        return await asyncio.to_thread(self._sync.markdown, params, timeout_ms=timeout_ms)

    async def article(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.article, params, timeout_ms=timeout_ms)

    async def screenshot(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> bytes:
        return await asyncio.to_thread(self._sync.screenshot, params, timeout_ms=timeout_ms)

    async def capture(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.capture, params, timeout_ms=timeout_ms)

    async def json(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.json, params, timeout_ms=timeout_ms)

    async def screenshot_url(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.screenshot_url, params, timeout_ms=timeout_ms)

    async def similar_sites(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.similar_sites, params, timeout_ms=timeout_ms)


class _AsyncSpa:
    def __init__(self, sync: _Spa) -> None:
        self._sync = sync

    async def templates(self, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.templates, timeout_ms=timeout_ms)

    async def extract(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.extract, params, timeout_ms=timeout_ms)

    async def inspect(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.inspect, params, timeout_ms=timeout_ms)


class _AsyncCdp:
    def __init__(self, sync: _Cdp) -> None:
        self._sync = sync

    async def create(self, params: Optional[Mapping[str, Any]] = None, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.create, params, timeout_ms=timeout_ms)

    async def list(self, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.list, timeout_ms=timeout_ms)

    async def close(self, session_id: str, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.close, session_id, timeout_ms=timeout_ms)

    async def get_version(self, session: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.get_version, session, timeout_ms=timeout_ms)

    async def live_token(self, session_id: str, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.live_token, session_id, timeout_ms=timeout_ms)


class _AsyncCloudBrowsers:
    def __init__(self, sync: _CloudBrowsers) -> None:
        self._sync = sync

    async def list(self, params: Optional[Mapping[str, Any]] = None, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.list, params, timeout_ms=timeout_ms)

    async def create(self, params: Optional[Mapping[str, Any]] = None, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.create, params, timeout_ms=timeout_ms)

    async def get(self, browser_id: str, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.get, browser_id, timeout_ms=timeout_ms)

    async def start(self, browser_id: str, params: Optional[Mapping[str, Any]] = None, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.start, browser_id, params, timeout_ms=timeout_ms)

    async def stop(self, browser_id: str, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.stop, browser_id, timeout_ms=timeout_ms)

    async def launch(self, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.launch, params, timeout_ms=timeout_ms)

    async def update(self, browser_id: str, params: Mapping[str, Any], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.update, browser_id, params, timeout_ms=timeout_ms)

    async def delete(self, browser_id: str, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.delete, browser_id, timeout_ms=timeout_ms)

    async def cdp_endpoint(self, browser_id: str, session_id: str, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.cdp_endpoint, browser_id, session_id, timeout_ms=timeout_ms)

    async def upload_file(self, browser_id: str, session_id: str, lease: Mapping[str, str], name: str, data: bytes, *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.upload_file, browser_id, session_id, lease, name, data, timeout_ms=timeout_ms)

    async def list_downloads(self, browser_id: str, session_id: str, lease: Mapping[str, str], *, timeout_ms: Optional[int] = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._sync.list_downloads, browser_id, session_id, lease, timeout_ms=timeout_ms)

    async def download_file(self, browser_id: str, session_id: str, file_id: str, lease: Mapping[str, str], *, timeout_ms: Optional[int] = None) -> bytes:
        return await asyncio.to_thread(self._sync.download_file, browser_id, session_id, file_id, lease, timeout_ms=timeout_ms)
