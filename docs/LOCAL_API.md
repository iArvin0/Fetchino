# Fetchino with Local Telegram Bot API

This deployment preserves individual files and uses the standard python-telegram-bot
interface against the official self-hosted Telegram Bot API server. Telegram documents
uploads up to 2000 MB in local mode. Fetchino uses a conservative **1900 MiB** cap
(1,992,294,400 bytes), below that ceiling. Audio is sent at its selected output quality;
there is no automatic compression or splitting. Photos above Telegram's photo-size
limit are still sent as documents.

## Credentials

Obtain your own `TELEGRAM_API_ID` and `TELEGRAM_API_HASH` from my.telegram.org.
The API server needs these two values. The Python bot needs its BotFather token and
numeric owner IDs. Website cookies or user-account login sessions are not required.
The API server credentials are not passed to the Python container or download workers.

## Docker deployment (recommended)

1. Stop any running Fetchino instance using this token.
2. Copy `.env.example` to `.env`, set `BOT_TOKEN`, `OWNER_IDS`, `TELEGRAM_API_ID`
   and `TELEGRAM_API_HASH`. Leave `BOT_API_MODE=local` and `MAX_FILE_MB=1900`.
3. If this bot previously used api.telegram.org, log it out **once** while the old
   polling process is stopped:

   ```sh
   python run.py --logout-cloud
   ```

   A successful logout prevents returning to the cloud Bot API for 10 minutes;
   local use can start immediately. Do not repeatedly run this during normal starts.
   Alternatively, build the Python image first and run the same command with its
   environment; it needs cloud network access. The command always targets the cloud
   endpoint even when BOT_API_MODE is local.

4. Start the two containers:

   ```sh
   docker compose up -d --build
   docker compose logs -f telegram-api fetchino
   ```

   The official C++ API server is compiled from source, which needs more build
   time and RAM than the Python image. `BOT_API_REF` is pinned to upstream commit
   `5df614c91dab8662cfbb24a501ec89949fdcfebb` (version 10.5). Review upstream changes
   and update this pin deliberately when upgrading.

The compose deployment exposes **no host API port**. Fetchino reaches the server at
`http://telegram-api:8081` on Docker's private network. Keep this service private:
its HTTP interface must not be published to the internet without access controls.
No VPN proxy is used for this internal API connection. A Windows proxy URL such as
127.0.0.1 refers to the container itself inside Docker; use a reachable proxy endpoint
for DOWNLOAD_PROXY only if the deployment requires one.

The volumes `fetchino-data` and `telegram-api-data` must persist. The API server may
retain uploaded/downloaded media too; budget disk for **both** services and monitor
usage. Do not delete either volume during routine updates. Do not run the same bot
against cloud and local endpoints simultaneously.

## Native Windows/Linux server

Build the official server using its build generator:
https://tdlib.github.io/telegram-bot-api/build.html

Set TELEGRAM_API_ID and TELEGRAM_API_HASH in the API server's environment, then run:

```sh
telegram-bot-api --local --http-port=8081 --dir=telegram-api-data
```

Set in Fetchino's `.env`:

```dotenv
BOT_API_MODE=local
BOT_API_URL=http://127.0.0.1:8081
MAX_FILE_MB=1900
MAX_WORKSPACE_MB=6000
DOWNLOAD_TIMEOUT=3600
```

Run `python run.py` after the API server starts. FFmpeg and ffprobe are still needed
for merging streams or audio conversion. Website access is separate: Local Bot API
does not fix YouTube anti-bot challenges or Radio Javan 403 responses.

## Migration and settings

On the first successful initialization after changing API mode, Fetchino resets
the persisted upload limit to the environment's MAX_FILE_MB and clears file-ID cache.
Subsequent admin changes persist. Cloud compatibility is available by explicitly
selecting BOT_API_MODE=cloud and MAX_FILE_MB=49 with appropriate workspace/time values.
Returning from local to cloud requires stopping/logging out the local bot first;
follow the official server's migration instructions rather than switching live.

Existing installations: edit the existing .env instead of overwriting the token or
owner IDs. Old values MAX_FILE_MB=49 and MAX_WORKSPACE_MB=300 will otherwise remain.

## Validation status

Run `python run.py --check-api` to test getMe against the configured endpoint without
starting polling or sending messages. `python run.py --check` checks local dependencies.

Configuration, endpoint selection, bypassing ambient proxies for internal API traffic,
streamed multipart handling and admin size bounds are tested without credentials.
Real API server startup, cloud-to-local migration and large Telegram delivery have
**not** been tested here because API ID/hash credentials were unavailable. Docker
is also unavailable in the authoring environment. Run the acceptance checklist on
the target server before treating this deployment as verified.

Official reference: https://github.com/tdlib/telegram-bot-api#usage
