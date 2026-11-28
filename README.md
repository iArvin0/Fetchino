<div align="center">

# 🐙 Fetchino

### Public media. One Telegram bot.

Download photos, videos and music with a bilingual interface and administration inside Telegram.

[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Release candidate](https://img.shields.io/badge/status-release%20candidate-orange)](CHANGELOG.md)
[![Checks](https://github.com/iArvin0/Fetchino/actions/workflows/ci.yml/badge.svg)](https://github.com/iArvin0/Fetchino/actions/workflows/ci.yml)

**English** · [فارسی](docs/README.fa.md)

[Installation](#installation) · [Architecture](docs/ARCHITECTURE.md) · [UI design](docs/UI_DESIGN.md) · [Testing](docs/TESTING.md) · [Local API](docs/LOCAL_API.md)

</div>

> **Version 1.1.0rc1 — release candidate.** Automated configuration and transport tests pass. Real Local Bot API migration and large-file Telegram delivery still require credentialed acceptance testing. See the [verification report](docs/BUILD_REPORT.md).

## Features

| For users | For administrators |
|---|---|
| Persian / English language selection | In-chat dashboard and 1 / 7 / 30 day statistics |
| Photos, videos, albums and music | Users, blocks, custom quotas and support replies |
| Video quality selection and audio extraction | Public/private required channels, all-or-any membership |
| Covers, available FA/EN subtitles, bounded playlists | Per-service switches and maintenance mode |
| Persistent queue, cancellation and recent requests | Editable welcome, help and media caption |
| Telegram file-ID cache for repeat requests | Confirmed copy/forward broadcasts and delivery reports |
| Explicit 192 / 96 kbps audio conversion | Owner / admin / support roles, audit, backups and CSV export |

Free and open source. Downloads use publicly accessible media without website accounts or browser cookies.

## Media sources

| Source | Download route |
|---|---|
| Instagram | Public posts, Reels and carousels through Instaloader, yt-dlp and anonymous fallback |
| Pinterest | Pin photos/videos and bounded boards through gallery-dl |
| SoundCloud | Public audio and bounded playlists through yt-dlp / FFmpeg |
| Radio Javan | Individual songs, podcasts and videos through the adapted public resolver |
| X / Twitter, Reddit, TikTok | Video extraction plus photo extraction attempts |
| YouTube | Videos, Shorts, audio, thumbnails, available subtitles and bounded playlists |
| Aparat, Facebook, Vimeo, Dailymotion, Twitch | Public video routes through yt-dlp |
| Other sites | Dedicated yt-dlp extractors; arbitrary generic fetch URLs are disabled |

**Availability depends on the exact URL, website and deployment IP.** A listed route is not a guarantee that every link works. Login-required/private media, DRM and direct Spotify audio downloads are unsupported. Local Bot API changes Telegram delivery limits; it does not remove source-site anti-bot checks or HTTP 403 responses.

## Large files

The recommended deployment uses the official **Local Telegram Bot API** server, which documents uploads up to **2000 MB**. Fetchino uses a conservative **1900 MiB** cap and streams multipart uploads without eagerly loading the entire file into RAM.

Files are not automatically split or compressed. Video choices are maximum source heights; ordinary audio mode explicitly converts to MP3 at 192 kbps, and 96 kbps is a separate user choice. Radio Javan prefers the available original source. Conversion cannot improve source quality. Cloud compatibility mode remains capped at 49 MiB.

## Architecture

```mermaid
flowchart LR
    User[Telegram user] <--> Telegram[Telegram platform]
    Telegram <--> API[Official Local Bot API]
    API <--> Bot[Fetchino / python-telegram-bot]
    Bot <--> DB[(SQLite)]
    Bot --> Worker[Download subprocess]
    Worker <--> Sites[Public media sources]
    Worker --> Files[Temporary files]
    Files --> Bot
```

The API server receives API ID/hash. The Python bot receives its BotFather token. Download workers receive neither. Compose keeps the API service internal and persists application/API data in separate volumes. See [architecture, state machine and database diagrams](docs/ARCHITECTURE.md).

## Installation

### Docker Compose — recommended

Requirements: Docker with Compose, a BotFather token, your numeric owner user ID, and your own API ID/hash from [my.telegram.org](https://my.telegram.org/apps).

```sh
git clone https://github.com/iArvin0/Fetchino.git
cd Fetchino
cp .env.example .env
# Edit .env before starting.
```

PowerShell: use `Copy-Item .env.example .env` instead of `cp`.

Set these private values:

```dotenv
BOT_TOKEN=your_botfather_token
OWNER_IDS=your_numeric_telegram_user_id
TELEGRAM_API_ID=your_api_id
TELEGRAM_API_HASH=your_api_hash
```

Then start both services:

```sh
docker compose up -d --build
docker compose logs -f telegram-api fetchino
```

Open your configured bot, send `/start`, then `/admin` from an owner account. The first build compiles the pinned official C++ API server and may take time. Do not expose port 8081 publicly or delete persistent volumes during updates.

**Migrating an existing bot:** stop its old polling process and follow [LOCAL_API.md](docs/LOCAL_API.md) before starting local mode. Cloud logout is a one-time migration step. After building the Python image, a Docker-only installation can run it with:

```sh
docker compose run --rm --no-deps fetchino python -m fetchino.main --logout-cloud
```

This command needs access to the cloud Telegram API. The Local API server also needs its own working connection to Telegram; a Python download proxy does not configure that server's transport.

### Native Python

Install Python 3.12+, FFmpeg/ffprobe and a current Node.js or Deno runtime for YouTube. Build/run the official Local Bot API server separately using [the platform-specific guide](https://tdlib.github.io/telegram-bot-api/build.html).

```sh
python -m venv .venv
# Linux/macOS:
. .venv/bin/activate
# Windows PowerShell instead:
# .\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

Configure `.env`, keep the API server running, then:

```sh
python run.py --check
python run.py --check-api
python run.py
```

`--check` inspects dependencies. `--check-api` makes a getMe request only; it does not poll or send messages. See [operations and recovery](docs/OPERATIONS.md).

## Configuration

| Variable | Purpose / local-mode default |
|---|---|
| `BOT_TOKEN` | BotFather token; required |
| `OWNER_IDS` | Positive numeric user IDs, comma separated; required |
| `TELEGRAM_API_ID`, `TELEGRAM_API_HASH` | Required by the official API server only |
| `BOT_API_MODE` | `local` in example/Compose; code fallback is `cloud` |
| `BOT_API_URL` | Native: `http://127.0.0.1:8081`; Compose sets its internal URL |
| `MAX_FILE_MB` | 1900 MiB local; maximum 49 MiB cloud |
| `MAX_WORKSPACE_MB` | 6000 MiB per job, including working/conversion files |
| `DOWNLOAD_TIMEOUT` | 3600 seconds per download |
| `WORKERS`, `QUEUE_LIMIT` | 2 concurrent workers / 50 active or queued requests |
| `DAILY_QUOTA`, `MAX_ITEMS` | 20 requests in a rolling 24h window / 10 files per request |
| `DEFAULT_LANGUAGE`, `DATA_DIR` | `fa` / `data` |
| `DOWNLOAD_PROXY` | `auto` detects the OS/environment HTTP(S) proxy; empty means direct |
| `TELEGRAM_PROXY` | Independent cloud API proxy; local API traffic bypasses it |
| `FFMPEG_LOCATION` | Optional FFmpeg/ffprobe directory; otherwise PATH |
| `BOT_API_REF` | Official API source commit, pinned in `.env.example` |

Admin changes to quota, file size and item count persist in SQLite. Changing API mode resets the saved upload cap to the environment value and clears cached file IDs. Existing `.env` files retain their old values until edited. Container loopback is not the Windows host: see the proxy notes in [LOCAL_API.md](docs/LOCAL_API.md).

## Administration and commands

| Role | Permissions |
|---|---|
| Owner | All features, delegated roles, broadcasts, backup and export |
| Admin | Stats, users/blocks/quotas, channels, services, settings, queue and support |
| Support | Find users and reply directly |

Make the bot a channel administrator before adding required public/private channels. Pending join requests must be approved. Choose membership in all channels or any one; administrators are exempt. Broadcasts require confirmation; interrupted broadcasts pause rather than replay unknown deliveries.

Commands: `/start`, `/help`, `/language`, `/status`, `/cancel`, `/support`, `/privacy`, `/delete_me`, `/admin`.

## Development and verification

```sh
python -m pip install -e ".[dev]"
python -m ruff check .
python -m ruff format --check .
python -m pytest -q
python -m pip wheel . --no-deps --wheel-dir wheelhouse
```

The recorded source verification has **89 passing tests** on Windows/Python 3.13. Tests cover database transactions, permissions, membership, cancellation, cache, broadcasts, worker limits, proxy behavior, Local API settings and actual PTB/HTTPX multipart serialization with a fake transport. This does not establish real large-file delivery.

GitHub Actions defines Python 3.12/3.13 on Windows/Ubuntu, wheel builds, Python Docker build, Compose validation and the pinned official API build. The badge above reflects actual GitHub workflow status, not a claim that hosted CI has already run.

- [Testing guide](docs/TESTING.md) and [live acceptance checklist](docs/ACCEPTANCE.md)
- [Verification report and known failures](docs/BUILD_REPORT.md)
- [UI navigation and wireframes](docs/UI_DESIGN.md)
- [Security and privacy](SECURITY.md), [contributing](CONTRIBUTING.md), [changelog](CHANGELOG.md)

## Project structure

```text
fetchino/          Telegram handlers, admin panel, persistence and isolated downloaders
tests/             Automated behavior and transport tests
docs/              Installation, architecture, UI design, operations and verification
scripts/           Clean source packaging
.github/           CI, issue and pull-request templates
Dockerfile         Python bot image
Dockerfile.bot-api Official Local Bot API build
compose.yaml       Two-service deployment
```

## License and credits

MIT © 2026 [Arvin / iArvin0](https://github.com/iArvin0). Adapted download engines retain their original license notices; see [THIRD_PARTY.md](THIRD_PARTY.md).

Repository: [iArvin0/Fetchino](https://github.com/iArvin0/Fetchino). The selected project bot handle is [@FetchinoBot](https://t.me/FetchinoBot); its current hosted availability is not certified by this repository. Forks run their own token and infrastructure.
