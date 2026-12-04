# Changelog

## 0.2.0 — 2026-12-04

- Adapt screenshot JSON URLs with credential-free, bounded PNG downloads; retain byte-returning screenshot methods.
- Add generic JSON and multi-format captures, new extraction/cache options and Similar Sites.
- Start saved cloud profiles without proxy overrides; accept summary responses, nullable CDP URLs and pending stops.
- Add profile update/delete, filters, CDP endpoint and connection-bound file upload/download methods.
- Reject removed launch calls with migration guidance; use a 160-second default HTTP budget.
- Update examples, installation guidance, credential redaction and contract tests.
- See MIGRATION.md for public type changes and source-install instructions.

## 0.1.0 - 2026-09-20

- Initial Python SDK with synchronous and asynchronous clients.
- Rendered HTML, Markdown, article extraction, and PNG screenshots.
- SPA extraction, remote CDP sessions, and persistent cloud browsers.
- Explicit timeouts, response validation, typed errors, and credential redaction.
