# Changelog

## 1.1.0rc1 — Local Bot API deployment

- Official Local Bot API sidecar built from pinned upstream version 10.5 commit.
- Internal-only API service with readiness checks and persistent data volume.
- Local/cloud endpoint selection, migration logout command and read-only API doctor.
- 1900 MiB conservative local upload cap; cloud compatibility remains 49 MiB.
- Streamed uploads with local-mode timeouts; no automatic splitting/compression.
- Admin size limits and stored setting migration follow the selected API mode.
- Windows proxy detection fixes, separate Telegram/download proxy settings.
- Correct file-ID caching when Telegram changes the uploaded media type.
- Quota, membership, album fallback, emoji captions and process termination fixes.
- Architecture, database/state diagrams, interface design, deployment and test docs.

This is a release candidate: actual Local API migration and large Telegram uploads
still require credentialed acceptance testing. The included CI workflow has not
been executed on GitHub in the source authoring environment.

## 1.0.0 — Initial source implementation

- Persian/English user interface and in-chat administration.
- Anonymous service adapters, persistent queue, quota, cache and cancellation.
- Required public/private channels, roles, broadcasts, support, backup and exports.
