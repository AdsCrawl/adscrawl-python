"""Public typing aliases for AdsCrawl request and response dictionaries.

Request dictionaries intentionally use the same camelCase JSON names as the
TypeScript SDK and HTTP API, so configurations can move between languages.
"""

from typing import Any, Dict, List, Literal, Mapping, MutableMapping, Union

JSONPrimitive = Union[str, int, float, bool, None]
JSONValue = Union[JSONPrimitive, List["JSONValue"], Dict[str, "JSONValue"]]
JSONObject = Dict[str, JSONValue]
WaitUntil = Literal["load", "domcontentloaded", "networkidle"]
RuntimeStatus = Literal["starting", "running", "stopping", "stopped"]
RequestParams = Mapping[str, Any]
ResponseData = Dict[str, Any]

__all__ = [
    "JSONPrimitive",
    "JSONValue",
    "JSONObject",
    "WaitUntil",
    "RuntimeStatus",
    "RequestParams",
    "ResponseData",
]
