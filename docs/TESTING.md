# Tests and verification

Install Python 3.12+ and development dependencies:

```sh
python -m pip install -e ".[dev]"
python -m ruff check .
python -m ruff format --check .
python -m pytest -q
```

Tests use temporary data directories and fake bot credentials. They do not load
the operator's token to contact Telegram or send messages. On Windows, asyncio uses
internal sockets, so restricted execution environments must allow those sockets.

## Coverage by behavior

| Test module | What is exercised |
|---|---|
| `test_database.py` | Atomic quota reservation, capacity, one active job, ownership, expiry, attempts, cancel/restart, cache expiry, online backup |
| `test_access.py` | Forged callbacks, revoked roles, blocked users, required-channel checks, valid selections, redaction, broadcasts |
| `test_security.py` | Unsafe URLs, lookalike domains, private IPs/DNS, token masking, one-instance lock |
| `test_jobs.py` | Albums, delivery accounting, actual returned media type, cache, cancel, no replay on ambiguous timeout |
| `test_worker.py` | Manifest/size caps, photo fallback, real subprocess startup, cleanup/path traversal, real worker timeout termination |
| `test_regressions.py` | Partial cancellation quota, emoji limits, failing channel in any-mode, maintenance, album rejection, fragment deletion |
| `test_runtime.py` | Proxy selection, Windows registry fallback, independent Telegram proxy, error classification and sanitized detail |
| `test_local_api.py` | Local/cloud endpoints/caps, private transport, mode migration, 70 MiB sparse file handed to upload without full buffering |
| `test_api_transport.py` | Real PTB and HTTPX multipart serialization with a custom fake HTTP transport; bounded file chunks and local URLs |
| `test_release.py` | Permission allowlist, clean source archive, relative documentation links |

The fake transport validates request/response wiring. It is not the official C++ API
server and cannot establish that Telegram accepts a particular large file.

## GitHub Actions

`.github/workflows/ci.yml` runs on pushes, pull requests and manual dispatch:

- Python 3.12 and 3.13 on Ubuntu and Windows: install, lint, formatting, tests, wheel build.
- Docker: build the Python image, dependency doctor, Compose configuration validation,
  build the pinned official API server and execute its `--help` command.

CI does not have private Telegram credentials, so it does not migrate a bot or
upload to real chats. The workflow is included in source; its hosted result becomes
available only after pushing the repository to GitHub.

## Manual checks before public operation

```sh
python run.py --check
python run.py --check-api
```

`--check` inspects local dependencies without network. `--check-api` performs only
getMe against the configured cloud/local endpoint; no polling, no user messages.
Run [ACCEPTANCE.md](ACCEPTANCE.md) for real channel/admin/download tests, migration,
70 MB and 1 GB uploads, cached resend, restart and cancellation. Record package
versions, server commit, date, endpoint mode and the exact source URL for results.

See [BUILD_REPORT.md](BUILD_REPORT.md) for verified outcomes and remaining gates.
