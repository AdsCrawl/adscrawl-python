# Migrate to the 0.2 API contract (Python)

Version 0.2.0 is prepared in this checkout and is not published by a Git commit. Use these source checks until a package/tag has been released. Verify the installed version after upgrading; 0.1.0 has incompatible screenshot, JSON and cloud-profile behavior.

```bash
python -m pip install .
PYTHONPATH=src python -m unittest discover -s tests -v
```

## JSON and multi-format capture

Use `json, capture, screenshot_url, similar_sites` for the new content operations. The old article method remains a deprecated alias, but now returns a generic object: fixed `content`, `textContent` or `length` fields are not guaranteed. Validate fields your application needs, or request an explicit JSON schema with a JSON configuration in `formats`.

With an authenticated client already initialized:

```python
result = client.capture({
    "url": "https://example.com",
    "formats": ["markdown", {"type": "json", "prompt": "Extract product names and prices", "schema": {"type": "object"}}, "screenshot"],
    "maxAge": 0, "storeInCache": False,
})
print(result["json"])
```

`formats` and `contentMode` are mutually exclusive. Every formats request returns a JSON envelope, even for one format. Markdown defaults to `extractionMode: page`; choose `article` for article-body extraction. `onlyMainContent` applies to page mode. `maxAge` is milliseconds; use zero to skip cache reads and `storeInCache: false` to skip writes.

## Screenshot compatibility

The HTTP endpoint returns `{"screenshot":"https://..."}`. The screenshot URL method returns that metadata. The existing screenshot convenience method performs the subsequent GET without forwarding the API key, validates PNG bytes and enforces the 8 MiB image limit. It still returns binary data. The SDK does not follow redirects or retry paid requests automatically.

HTTP calls default to 160 seconds per request. The server task timeout is separate; increase the HTTP deadline when selecting a longer task timeout. Screenshot capture and image download are two requests.

## Saved cloud profiles, CDP and Live

Use `cloud_browsers` to create the saved profile and then start its ID with empty options. Save routing, cookies and fingerprint in `browserSettings` on create/update. Start accepts `includeCdp` and `apiKeyId`; old top-level proxy/cookie/fingerprint overrides are rejected with migration guidance. The removed launch method fails locally instead of calling the removed endpoint.

List and detail responses contain profile summaries and may omit `browserSettings`. List filters include page, pageSize, remark, status, region and repeated IDs. Update replaces editable browser settings; supply all settings to retain. Omitting cookies preserves saved cookies; an empty cookie list clears them. An empty accounts list clears saved accounts.

The start result includes `runtime.sessionId`, owner-authenticated `runtime.connectUrl` and a possibly null `runtime.cdpBaseUrl`. `cdpErrorCode` explains CDP issuance failure while the browser may still be running. Request a new endpoint for that session instead of starting again. A user can watch Live and manually complete login or verification while an Agent uses CDP. Keep signed URLs private.

Stop may return 202 with status `stopping`; poll get until `stopped`. Closing CDP or Live does not stop the instance. Delete requires a stopped profile and removes its saved data. The runnable cloud-browser example confirms shutdown and reports an unconfirmed stop explicitly.

## Connection-bound file operations

Available methods: `cdp_endpoint / upload_file / list_downloads / download_file` under `cloud_browsers`. Arguments follow the source signatures: browser ID, runtime session ID, lease, filename and bytes for upload; browser ID, runtime session ID, download ID and lease for download.

1. Obtain the signed endpoint and connect a raw CDP WebSocket.
2. On that root connection, send `AdsCrawl.getFileLease` with empty params, without a page sessionId.
3. Build the lease from the endpoint's `cdpToken` and returned `connectionId` / `leaseId`.
4. Upload bytes (32 MiB maximum), then bind exactly one returned file ID with `DOM.setFileInputFiles` on the same connection, including backendNodeId and the current loaderId.
5. For downloads, enable `Browser.setDownloadBehavior` on the root connection, list until completed, then fetch bytes (128 MiB maximum).

The SDK supplies API-key, CDP-token and lease headers and exact upload length. It does not create or manage WebSocket leases on your behalf. Keep the originating connection open: closing it invalidates its lease and deletes its uploads. Do not retry an upload automatically after `CLOUD_CDP_UPLOAD_UNCONFIRMED`.

## Similar websites

The Similar Sites method accepts `url`, optional `limit` (1–20, default 10), `countryCode` and `timeoutMs`. Results may be empty or fewer than the limit. Candidate URLs, metadata and scores are preserved; do not strip path/query/fragment from special-host URLs.

## Release and installation

Publish the tested package/tag using this repository's RELEASING.md, then verify a clean install from the public registry before changing downstream pinned versions or announcing availability. Do not overwrite an existing release. Go/Composer versions come from Git tags; a local commit alone does not update their install sources.

[Content API](https://docs.adscrawl.net/api-reference/html) · [Cloud browsers](https://docs.adscrawl.net/api-reference/cloud-browsers-start) · [File protocol](https://docs.adscrawl.net/guides/cloud-browser-cdp-files) · [Similar Sites](https://docs.adscrawl.net/api-reference/similar-sites)

All new methods are also available on AsyncAdsCrawl and its cloud_browsers namespace. Cancelling an async wrapper does not terminate the remote runtime; confirm stop separately.
