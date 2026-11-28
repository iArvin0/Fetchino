# Security and privacy

Report vulnerabilities privately to the maintainer through the GitHub profile's
contact link. Do not include tokens or private account details in public issues.

- Local Bot API requires your own api_id/api_hash in the API server; these are never
  passed to the Python bot container or downloader workers. No userbot, browser cookies,
  website accounts or website API keys are loaded. The operator can configure an
  HTTP(S) download proxy; by default the OS/environment proxy is detected.
- Put secrets in `.env`; never commit it. Owner IDs are numeric Telegram user IDs.
- Every admin callback and pending admin action checks the current role. The owners
  in the environment cannot be removed through the bot. Backups and user exports
  are owner-only and contain user data. Backups do not contain the BotFather token.
- Downloader subprocesses receive a minimal environment without the bot token.
  Their Python network connections reject private/non-global IPs, including DNS
  resolutions and redirects. Only HTTP(S) input URLs on standard ports are accepted;
  arbitrary generic URLs and IP-literal input URLs are rejected.
- The exact operator-selected proxy endpoint is exempt from the private-address
  socket guard so a Windows loopback proxy can work. The trusted proxy must enforce
  outbound destination restrictions too: proxy-side DNS/CONNECT resolution cannot
  be inspected by the application's socket guard. Never accept proxy settings from
  Telegram users. Use direct access and infrastructure egress rules on public servers
  if a suitably restricted proxy is not available.
- Do not expose an unrestricted fetch proxy. Run the container without host network,
  cloud credentials or privileged access. For untrusted public traffic, also block
  private/metadata network ranges at the infrastructure firewall; application guards
  are defense in depth, not a replacement for host network isolation.
- Workers have deadlines, aggregate workspace limits and cancellation; Docker adds
  CPU, memory and process limits. File-size checks apply before Telegram delivery.
- SQLite and temporary downloads are local. Requests/audit are retained 90 days,
  Telegram file-ID cache 30 days. Users can request redaction with `/delete_me`;
  block state and last-24-hour quota records remain to prevent abuse. Existing
  Telegram messages and separately downloaded administrator backups are not erased.
- Logs rotate. Raw worker logs are temporary and deleted with the job directory.
  Application log formatting masks BotFather tokens, including exception text.
- Forced-channel checks fail closed when Telegram cannot confirm membership.
  A pending join request is not an approved membership.

Dependency updates need testing: site extractors change frequently. Run CI and
the manual acceptance checklist before promoting an update to your public bot.
