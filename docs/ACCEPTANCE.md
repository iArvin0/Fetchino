# Acceptance checklist

Automated tests do not make public-site or Telegram requests. They exercise quotas,
queue state, access control, membership errors, broadcasts, uploads via fake responses,
cache behavior, redaction and input safety. Live support must be checked separately.

## Telegram (needs a test BotFather token and two test users)

- [ ] Start in both languages; buttons and `/help`, `/status`, `/cancel` work.
- [ ] Owner sees admin menu; a normal user cannot invoke an admin callback.
- [ ] Add public/private channels with the bot as administrator.
- [ ] Non-member is blocked, approved member is accepted, leave/rejoin is rechecked.
- [ ] Revoked bot channel permissions show a recoverable error and do not allow downloads.
- [ ] Quota and one-active-job limits work for normal users.
- [ ] Send media album, audio and document; verify cached resend.
- [ ] Cancel queued and running jobs; restart with one active and one queued job.
- [ ] Test support reply, blocked user and delegated admin/support roles.
- [ ] Broadcast a harmless test message to test users; verify preview/confirmation,
      cancellation, restart/resume and blocked-recipient counts.
- [ ] Download and inspect owner backup/CSV; restore backup in a separate test deployment.

## Public media matrix

Use media you own or may download. Record the date, URL, package versions, output type
and result. A single passing URL does not establish full website coverage.

| Service | Cases |
|---|---|
| Instagram | single photo, Reel, mixed carousel, unavailable/login-required link |
| Pinterest | pin photo, pin video, board capped at configured item count |
| SoundCloud | track, bounded playlist, unavailable track |
| Radio Javan | rj.app song, canonical song, podcast, video |
| X | photo-only, video, multi-photo, GIF/video |
| YouTube | short video 360/720, audio, thumbnail, subtitles, bounded playlist |
| TikTok | public video, photo post, short URL |
| Reddit | photo, hosted video with audio |
| Aparat | short public video |
| Other | Vimeo/Dailymotion/Twitch and one other explicit yt-dlp extractor |

- [ ] Local API: send 70 MB and 1 GB files intact; verify duration, checksum, cancellation and cached resend.
- [ ] Files above the configured cap fail cleanly. Cloud mode still rejects >49 MiB.
- [ ] Verify cloud logout/migration and that API ID/hash never reach the Python container.
- [ ] Timeout/aggregate disk cap terminates worker and frees temporary storage.
- [ ] No credentials/cookies are requested or loaded.
- [ ] Public URLs redirecting to private addresses are refused.

## Deployment

- [ ] `docker build` and `python run.py --check` succeed on the target platform.
- [ ] Restart preserves database/settings, and one-instance lock prevents duplicate workers.
- [ ] Container uses non-root user, bounded resources and persistent volume.
- [ ] `.env`, database, exports, logs and downloaded media are absent from Git history.

See `BUILD_REPORT.md` for checks actually performed for this source delivery.
