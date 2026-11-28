# Verification report — 2026-11-27

Version: **1.1.0rc1**. This is a GitHub-ready source release candidate. It has not
been certified as a working production Local Bot API deployment.

## Completed checks

| Check | Outcome |
|---|---|
| Python 3.13 / Windows automated tests | **89 passed** |
| Same suite with yt-dlp 2026.11.23 in the workspace virtual environment | **89 passed** |
| Ruff lint and formatting | Passed |
| Python wheel build | `fetchino-1.1.0rc1-py3-none-any.whl` built successfully |
| PTB Local API construction | Local origin, file origin and local_mode verified |
| Actual PTB + HTTPX multipart with fake HTTP transport | Streamed chunks, local URL and response parsing verified |
| 70 MiB sparse upload source | File handle retained; no eager whole-file load in upload wrapper |
| Official API source pin | Upstream commit `5df614c91dab8662cfbb24a501ec89949fdcfebb` (version 10.5) |
| Clean source packaging | Runtime directories, .env, logs, databases and bytecode excluded |

The suite covers quota/cancel races, access control, expired/foreign callbacks,
required-channel errors, broadcasts, media reclassification, album fallback, emoji
caption limits, temporary-file races, worker startup/timeout/cleanup, proxy detection,
mode migration, archive filtering and documentation links. See [TESTING.md](TESTING.md).

## Earlier live observations on this computer

- The supplied Instagram Reel `DdB_ShdMlQE` downloaded anonymously after the Windows
  proxy fix: MP4, **13,081,351 bytes**, with caption. This was extraction/download
  verification, not a test of every Instagram URL.
- A real two-second synthetic WAV was converted with FFmpeg through yt-dlp's audio
  and metadata postprocessors. Mutagen verified 2.038 seconds, about 192 kbps and title.
- Cloud Bot API `Application.initialize()/getMe` succeeded with the configured token
  and detected Windows proxy. No messages were sent during that probe.
- The user's runtime database recorded a successful Instagram request; supplied logs
  exposed a media-type caching bug after cover delivery, now regression-tested.

## Known external failures

- YouTube `VmKq19br58c` requested sign-in/anti-bot verification with both yt-dlp
  2026.8.19 and 2026.11.23 on the tested connection.
- Radio Javan's supplied `rj.app` link returned HTTP 403 in the user's deployment.
- A Vimeo sample rejected the TLS fingerprint. Curl impersonation is disabled in
  the guarded worker; those sources may remain unsupported in this mode.
- Direct Spotify DRM downloads are unsupported.

These failures are not fixed by the Local Bot API transport. No website accounts,
cookies or login sessions were introduced.

## Not yet performed

- Build/run of the C++ Local Bot API Docker image: Docker is absent here.
- Real Local Bot API authentication, cloud logout/migration or large Telegram upload:
  the required API ID/hash were unavailable.
- Real 70 MB / 1 GB Telegram delivery, cached resend and cancellation during upload.
- Full service-by-service live acceptance from the production server's IP.
- Hosted GitHub Actions run: workflow included, repository not published here.

These acceptance gates are in [ACCEPTANCE.md](ACCEPTANCE.md). Fake transports and
unit tests do not establish those outcomes. The official server build and Compose
validation are included in CI for execution after pushing the source.

## Source release boundaries

No repository has been published by this task. The archive includes code, tests,
Docker/Compose, CI, setup guides, architecture/state/ER diagrams, UI design, licenses
and contribution templates. Private .env, Telegram data, downloaded media, local
FFmpeg binaries, virtual environments and build caches are excluded.

The existing private .env was not switched to Local API without credentials. New
installations use `.env.example`; existing operators must follow [LOCAL_API.md](LOCAL_API.md)
to change mode and raise the old 49 MiB/workspace limits deliberately.
