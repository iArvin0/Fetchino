# Operations

## First launch

Set a token and at least one numeric owner ID. Owners should send `/start` so Telegram
allows the bot to send them support messages. Use `/admin`, add channels only after
making the bot their administrator, and verify membership with a separate non-admin
account. Owner access does not prove the membership gate works because owners are exempt.

Only one process may use a data directory. The OS file lock releases automatically
after a crash. Separate data directories with the same token are still invalid:
Telegram supports one polling consumer for that bot. Run a single deployment.

## Resource budget

Start with 2 workers and approximately 1 GB RAM. Measure actual CPU, disk and network
usage with your workload. Local-mode jobs default to a 6000 MiB workspace and a 3600-second
deadline; these are polled limits and may briefly overshoot between checks.
The Docker container enforces an additional shared 1 GB RAM/2 CPU limit.
The Local API sidecar has a separate 2 GB RAM/2 CPU limit. Allow persistent disk
for both volumes and up to WORKERS × MAX_WORKSPACE_MB for temporary workspaces.

The bot remains responsive while download subprocesses run. Cancelling a queued job
is immediate; a running subprocess is terminated at the next poll. An upload already
accepted by Telegram cannot be retracted by cancellation; later batches are stopped.
Uncertain Telegram timeouts are not retried automatically to avoid duplicate uploads.

Active downloads are marked interrupted on restart; they are not replayed. Queued
requests remain queued and re-check account status, channel membership and service
settings before execution. Temporary job folders are cleaned at startup.

## Backups and restore

Use owner `/admin` → database backup. This uses SQLite's online backup API, including
committed WAL contents. Backups include personal data and should be stored privately.

To restore: stop the bot, back up the current data directory, replace
`data/fetchino.sqlite3` with the downloaded backup, and remove old `-wal`/`-shm` files
belonging to the replaced database **while the bot is stopped**. Start the bot and
check owner access, channels and settings. Owner identities still come from `.env`.

In Docker, the data directory is a named volume mounted at `/app/data`. Do not run
`docker compose down -v` unless you intend to erase that volume.

## Updating

Back up first. Update source and rebuild with `docker compose up -d --build`.
For local installations, update extractors in the virtual environment:

```sh
python -m pip install -U "yt-dlp[default]" gallery-dl instaloader
python -m pytest -q
```

Retest representative public links before exposing the update to users. Extractor
dependencies intentionally allow updates because website changes frequently require
them. Record your validated package versions with `pip freeze` for reproducible
production deployments. Do not assume a future dependency release is compatible.

## Troubleshooting

- `Conflict: terminated by other getUpdates`: another deployment uses the same token.
- Membership error: check bot channel-admin permissions and channel ID. A join URL
  alone is not enough for membership API checks.
- Download unavailable: verify the link is public in a logged-out browser, then check
  extractor updates. Some sites block cloud IP ranges; login is intentionally unsupported.
- Audio/video conversion failure: run `python run.py --check` and install FFmpeg.
- YouTube challenge/format failure: update yt-dlp and install a supported JS runtime.
- Large file: lower quality or download a shorter item; changing the environment above
  the configured cap is rejected. Local API supports a conservative 1900 MiB cap;
  cloud mode stays at 49 MiB. See LOCAL_API.md before migration.
- Broadcast paused: open campaigns in the owner panel and resume pending recipients.
  `unknown` records mean delivery was interrupted; these are not resent automatically.

Statistics count requests, not individual media files, and cover retained history
(90 days). Transferred bytes are delivered media bytes, including cached sends; they
are not a measurement of the server network interface or extraction bandwidth.

The release does not include payments, userbot sessions, a web dashboard, user-supplied
cookies, hosted download links, private-media bypass or guaranteed livestream recording.
