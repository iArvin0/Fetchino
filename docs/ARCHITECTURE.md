# Fetchino architecture

Fetchino is a single Python polling application with bounded subprocess workers,
SQLite persistence and an official Local Telegram Bot API sidecar. The bot has no
public web dashboard. Users and administrators operate through Telegram messages
and inline buttons. This document describes implemented behavior, not a future plan.

## Deployment and trust boundaries

```mermaid
flowchart LR
    U[Telegram user / administrator] <--> T[Telegram platform]
    T <--> A[Official Local Bot API :8081]
    A <--> B[Fetchino / python-telegram-bot]
    B <--> D[(SQLite / persistent volume)]
    B --> Q[Queue worker tasks]
    Q --> W[Isolated downloader subprocess]
    W <--> S[Public media websites]
    W --> F[Temporary job directory]
    F --> B
    A <--> V[(API server volume)]
    K[API ID + API hash] --> A
    O[Bot token + owner IDs] --> B
```

- The API server gets API ID/hash. The Python container gets the bot token and owners.
- Download subprocesses get a minimal environment, URL, mode, resource caps and the
  operator's optional download proxy. They do not get Telegram credentials or `.env`.
- Compose exposes no API host port. Native installations must keep port 8081 private.
- Files are streamed as multipart uploads to the API server. No shared filesystem
  path between the two containers is required. The server receives the file contents.
- Local API traffic bypasses ambient proxies. Website traffic may use DOWNLOAD_PROXY.
  The official API server still needs its own working route to Telegram's network;
  setting a Python HTTP proxy does not configure the C++ server's MTProto transport.

## Request lifecycle

```mermaid
sequenceDiagram
    participant U as User
    participant B as Bot handlers
    participant DB as SQLite
    participant W as Download subprocess
    participant API as Local Bot API
    U->>B: Public URL
    B->>B: Private chat, block, maintenance and membership checks
    B->>DB: Store expiring selection (1 hour)
    B-->>U: Media / quality / audio choices
    U->>B: Choose format
    B->>DB: Transaction: quota, attempts, capacity, one-active-job
    B-->>U: Queued + cancel button
    B->>DB: Atomically claim oldest job
    B->>B: Recheck user, membership and enabled service
    alt File-ID cache hit
        B->>API: Resend cached file_id
    else New download
        B->>W: URL + mode + caps; no Telegram secrets
        W-->>B: JSON manifest / categorized error
        B->>B: Validate paths, sizes and membership
        B->>API: Stream file / album multipart
        API-->>B: Message with actual media type and file_id
        B->>DB: Account delivery and cache successful complete result
    end
    B->>DB: Final request status
    B-->>U: Delivered / partial / actionable error
    B->>B: Delete temporary files
```

The queue includes reserved quota slots. Completed, partial and already-delivered
cancelled requests consume the rolling 24h quota. Failed/cancelled attempts with no
delivered media are refunded; a separate five-attempts-per-minute limit remains.

## Job state machine

```mermaid
stateDiagram-v2
    [*] --> queued: validated selection + quota reservation
    queued --> running: claim transaction
    queued --> cancelled: user/admin cancellation
    running --> success: all requested eligible media delivered
    running --> partial: some media delivered and others skipped/failed
    running --> failed: no successful delivery
    running --> cancelled: cancel stops subsequent work
    running --> interrupted: process restart/shutdown
    success --> [*]
    partial --> [*]
    failed --> [*]
    cancelled --> [*]
    interrupted --> [*]
```

Queued jobs survive restarts. Running jobs become interrupted and are not replayed.
Cancellation terminates the download worker and stops later upload batches. A request
already accepted by Telegram cannot be recalled. Network timeouts during sends have
an ambiguous outcome, so they are not automatically replayed. Only explicit Telegram
rate-limit responses are retried. Broadcast deliveries use `unknown` for ambiguity.

## Data model

```mermaid
erDiagram
    USERS ||--o{ JOBS : requests
    USERS ||--o{ REQUESTS : selections
    USERS ||--o{ DELIVERIES : recipients
    CAMPAIGNS ||--o{ DELIVERIES : contains
    USERS {
        int id PK
        text name
        text lang
        real created
        real seen
        int blocked
        int reachable
        int quota
    }
    REQUESTS {
        text id PK
        int user_id
        text url
        text service
        real created
    }
    JOBS {
        text id PK
        int user_id FK
        text url
        text service
        text mode
        text status
        int message_id
        int sent
        int bytes
        text cache_key
    }
    CAMPAIGNS {
        text id PK
        int admin_id
        int source_chat
        int source_message
        text kind
        text status
    }
    DELIVERIES {
        text campaign PK
        int user_id PK
        text status
    }
```

Supporting tables: `settings` (JSON values), `channels` (IDs and join URLs), `admins`
(delegated roles), `audit` (actor/action/detail/time) and `cache` (media file IDs).
ER links describe ownership; only jobs.user_id is an enforced SQL foreign key.
A partial unique index guarantees one queued/running job per user. SQLite WAL and
short transactions provide persistence without an external database service.
One OS-held lock protects the data directory; run one polling deployment per token.

## Module map

| Module | Responsibility |
|---|---|
| `main.py` | CLI, process lock, logging/redaction, dependency/API checks, cloud logout |
| `config.py` | Validated environment settings, local/cloud caps and endpoint |
| `bot.py` | User commands, membership, download menus, PTB endpoint construction |
| `admin.py` | Roles, settings, users, channels, statistics, campaigns, exports/backups |
| `db.py` | Transactions, persistence, queue claims, quota, cache and recovery |
| `jobs.py` | Worker supervision, limits, upload streaming, cancellation and delivery accounting |
| `worker.py` | Anonymous yt-dlp/gallery-dl routing, subprocess JSON protocol |
| `security.py` | URL normalization, service matching, public-destination socket guard |
| `runtime.py` | Proxy selection, sanitized diagnostics and error categorization |
| `i18n.py` | User-facing Persian/English messages |
| `vendor/` | Adapted author's Instagram and Radio Javan resolvers with licenses |

## Design decisions and practical limits

1. **Local Bot API:** keeps python-telegram-bot's interface and supports large uploads.
   The conservative cap is 1900 MiB, below the documented 2000 MB ceiling.
2. **Streaming multipart:** avoids loading multi-gigabyte files in RAM. Albums are
   up to ten photo/video items. Rejected local albums fall back to document sends.
3. **Subprocess extraction:** supports deadlines and cleanup despite blocking third-party
   libraries. Docker adds CPU/RAM/process caps; monitored disk caps can briefly overshoot.
4. **No automatic quality reduction/splitting:** the selected audio conversion or video
   height is explicit; files exceeding caps receive a size error. 96 kbps is an explicit
   user option. Conversion does not improve the original source's quality.
5. **Anonymous website access:** no account login/cookies. Availability changes with
   extractor versions, site policy and server IP. Spotify DRM download is unsupported.
6. **Public URL guard:** Python sockets reject private destinations except the exact
   trusted operator proxy endpoint. Proxy-side destination enforcement is the operator's
   responsibility. External network downloaders/curl impersonation are disabled.
7. **Bounded retention:** requests expire after one hour; jobs/audit/campaigns after
   90 days; Telegram cache after 30 days. API server files need separate disk management.

See [Local API](LOCAL_API.md), [UI design](UI_DESIGN.md), [testing](TESTING.md) and
[security](../SECURITY.md). No claim of successful real large-file Telegram upload
is made by these diagrams; that acceptance gate needs API credentials.
