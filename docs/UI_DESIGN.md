# Telegram interface design

The interface uses inline keyboards in private chats. There is no separate website.
Persian is the default; the language menu also offers English. Custom welcome, help
and caption strings are editable by administrators and stored in SQLite.

## User navigation

```mermaid
flowchart TD
    Start[/start] --> Home[Welcome + main menu]
    Home --> Services[Services list]
    Home --> Account[Quota + current job + recent requests]
    Home --> Language[Persian / English]
    Home --> Help[Help]
    Home --> Support[Compose support message]
    URL[Send URL] --> Gate{Member and permitted?}
    Gate -->|No| Join[Required channel links + Check membership]
    Gate -->|Yes| Format[Service-specific choices]
    Format --> Queue[Queued / Cancel]
    Queue --> Download[Downloading / Cancel]
    Download --> Upload[Uploading / Cancel]
    Upload --> Result[Media + caption / clear failure]
```

Example layout (text wireframe, not a live screenshot):

```text
🐙 به فچینو خوش آمدی!
لینک عمومی عکس، ویدئو یا آهنگ را بفرست.

[ 📥 سرویس‌ها          ][ 📊 حساب من         ]
[ 🌐 فارسی / English  ][ راهنما              ]
[ ✉ پشتیبانی                                ]
[ ⚙ مدیریت ]  ← visible only to delegated admins/owners
```

Download menu rules:

| Service type | Choices |
|---|---|
| Instagram / Pinterest / Radio Javan | Receive media |
| SoundCloud | Receive audio, cover, playlist, explicit 96 kbps option |
| Other video routes | Receive media, 360p/720p/1080p maximum height, audio, cover, 96 kbps |
| YouTube / generic explicit extractors | Above plus bounded playlist and FA/EN subtitles |
| Vimeo | Video options plus subtitles where available |

Some combinations depend on the actual source (a photo-only post has no audio).
The same URL is not downloaded until the user selects an option. Selections expire
after one hour; expired buttons ask for the URL again.

## Administration navigation

```mermaid
flowchart TD
    Admin[/admin] --> Stats[1 / 7 / 30 day statistics]
    Admin --> Users[Users / ID search]
    Users --> User[User detail]
    User --> Block[Block / Unblock]
    User --> Quota[Custom quota]
    User --> Reply[Direct reply]
    Admin --> Channels[Required channels / all-or-any / enabled]
    Admin --> Services[Enable or disable a service]
    Admin --> Settings[Maintenance / caps / editable texts]
    Admin --> Broadcast[Copy or forward broadcast draft]
    Broadcast --> Confirm[Confirm / Cancel]
    Confirm --> Reports[Delivery report / Resume pending]
    Admin --> Roles[Owner-only delegated roles]
    Admin --> Backup[Owner-only backup and CSV export]
    Admin --> Queue[Active queue / cancel a job]
    Admin --> Audit[Recent administrator actions]
```

Permissions are rechecked for every callback and pending form submission. Button
visibility is a convenience, not the authorization boundary. Owners come from
OWNER_IDS, normal admins have an explicit allowlist, support can find/reply to users.
Pending text inputs expire after ten minutes and `/cancel` exits input mode.

## Failure messages and recovery

| Situation | User action |
|---|---|
| Membership missing | Join listed channels and press Check membership |
| Selection expired | Send URL again |
| One request already active | Wait or cancel |
| Quota exhausted | Wait for the rolling 24-hour window |
| Proxy/network error | Operator checks connectivity; detailed errors stay in logs |
| Login/anti-bot challenge | Try a publicly accessible source or another permitted connection |
| Site 403/429 | Retry later; operator checks site/extractor availability |
| Oversized output | Actual size shown where known; choose a different explicit format |
| FFmpeg missing | Operator installs/configures FFmpeg |
| Unsupported DRM | Direct download is unavailable |

Status messages are edited in place. The cancel button stops later work; a file
already accepted by Telegram remains delivered. Captions are truncated according to
UTF-16 length to handle emoji safely. Original media captions are treated as plain
text, not executable markup. A partial result is labeled partial, not complete.
