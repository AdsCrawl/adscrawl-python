"""AdsCrawl exceptions and credential redaction helpers."""

import re
from typing import Any, Iterable, Mapping, Optional


class AdsCrawlError(Exception):
    """Base class for SDK errors."""


class AdsCrawlAPIError(AdsCrawlError):
    """A non-successful response returned by the AdsCrawl API."""

    def __init__(self, status: int, body: Any, headers: Mapping[str, str]) -> None:
        data = body if isinstance(body, dict) else {}
        message = data.get("error") if isinstance(data.get("error"), str) else f"AdsCrawl API returned HTTP {status}"
        super().__init__(message[:2048])
        self.status = status
        self.body = body
        self.code = data.get("code") if isinstance(data.get("code"), str) else None
        self.id = data.get("id") if isinstance(data.get("id"), str) else None
        self.trace_id = headers.get("x-trace-id") or (
            data.get("traceId") if isinstance(data.get("traceId"), str) else None
        )
        self.request_id = headers.get("x-request-id")


class AdsCrawlTimeoutError(AdsCrawlError):
    """The HTTP deadline elapsed; remote work may still be running."""

    def __init__(self, timeout_ms: int) -> None:
        self.timeout_ms = timeout_ms
        super().__init__(
            f"AdsCrawl request timed out after {timeout_ms}ms. "
            "Remote work may still be running; inspect sessions before retrying."
        )


class AdsCrawlConnectionError(AdsCrawlError):
    """The API could not be reached or the response could not be read."""

    def __init__(self) -> None:
        super().__init__("Unable to complete the AdsCrawl request. Check your network and service availability.")


class AdsCrawlResponseError(AdsCrawlError):
    """The API returned an invalid or unexpected response."""


_SENSITIVE_KEY = re.compile(
    r"^(api[-_]?key|x-api-key|authorization|password|username|cookies?|token|controlToken|cdpToken|leaseId|"
    r"webSocketDebuggerUrl|cdpBaseUrl|controlUrl|connectUrl)$",
    re.IGNORECASE,
)
_QUERY_SECRET = re.compile(r"([?&](?:token|controlToken|cdpToken|leaseId|apiKey|api_key)=)[^&#\s\"<>]+", re.IGNORECASE)
_URL_CREDENTIALS = re.compile(r"(\b(?:https?|socks5)://)[^\s/@]+:[^\s/@]+@", re.IGNORECASE)


def redact(value: Any, secrets: Iterable[str]) -> Any:
    """Return a copy with known credentials and secret-shaped fields removed."""
    if isinstance(value, str):
        text = value
        for secret in secrets:
            if secret:
                text = text.replace(secret, "[REDACTED]")
        text = _QUERY_SECRET.sub(r"\1[REDACTED]", text)
        return _URL_CREDENTIALS.sub(r"\1[REDACTED]@", text)
    if isinstance(value, list):
        return [redact(item, secrets) for item in value]
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if _SENSITIVE_KEY.match(str(key)) else redact(item, secrets)
            for key, item in value.items()
        }
    return value


def collect_secrets(value: Any) -> list[str]:
    """Collect request credentials that a failed gateway might echo."""
    found: list[str] = []
    if isinstance(value, list):
        for item in value:
            found.extend(collect_secrets(item))
    elif isinstance(value, dict):
        for key, item in value.items():
            if key == "cookies" and isinstance(item, list):
                for cookie in item:
                    if isinstance(cookie, dict) and isinstance(cookie.get("value"), str):
                        found.append(cookie["value"])
            elif re.match(r"^(password|username|token|controlToken)$", str(key), re.IGNORECASE) and isinstance(item, str):
                found.append(item)
            else:
                found.extend(collect_secrets(item))
    return found
