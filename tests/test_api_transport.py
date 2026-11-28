"""Exercise real PTB serialization/HTTPX multipart, without Telegram credentials."""

import asyncio
from pathlib import Path

import httpx
from telegram import Bot, InputFile, InputMediaPhoto, InputMediaVideo
from telegram.request import HTTPXRequest


def test_real_ptb_multipart_is_streamed_and_reaches_local_url(tmp_path):
    path = tmp_path / "example.mp3"
    path.write_bytes(b"audio-test" * 20000)
    requests = []

    async def handler(request):
        chunks = []
        count = 0
        async for chunk in request.stream:
            chunks.append(len(chunk))
            count += len(chunk)
        requests.append((str(request.url), request.headers.get("content-type", ""), count, chunks))
        if request.url.path.endswith("getMe"):
            result = {"id": 123456, "is_bot": True, "first_name": "Fetchino"}
        else:
            result = {
                "message_id": 1,
                "date": 0,
                "chat": {"id": 2, "type": "private"},
                "audio": {"file_id": "returned-audio", "file_unique_id": "unique", "duration": 1},
            }
        return httpx.Response(200, json={"ok": True, "result": result})

    async def check():
        class StreamingTransport(httpx.AsyncBaseTransport):
            async def handle_async_request(self, request):
                return await handler(request)

        transport = StreamingTransport()
        request = HTTPXRequest(httpx_kwargs={"transport": transport, "trust_env": False})
        async with Bot(
            "123456:FAKE", base_url="http://local-api:8081/bot", local_mode=True, request=request
        ) as bot:
            with path.open("rb") as stream:
                source = InputFile(stream, filename=path.name, read_file_handle=False)
                message = await bot.send_audio(2, source, write_timeout=3600)
                assert message.audio.file_id == "returned-audio"
        assert requests[-1][0] == "http://local-api:8081/bot123456:FAKE/sendAudio"
        assert requests[-1][1].startswith("multipart/form-data")
        assert requests[-1][2] > path.stat().st_size
        # The HTTPX multipart layer reads the source in bounded chunks.
        assert max(requests[-1][3]) <= 65536

    asyncio.run(check())


def test_real_ptb_album_preserves_streaming_handles(tmp_path):
    path = tmp_path / "video.mp4"
    path.write_bytes(b"media" * 100)
    with path.open("rb") as first, path.open("rb") as second:
        photo = InputMediaPhoto(InputFile(first, read_file_handle=False))
        video = InputMediaVideo(InputFile(second, read_file_handle=False))
        assert photo.media.input_file_content is first
        assert video.media.input_file_content is second


def test_compose_credentials_are_isolated_to_api_server():
    # Structural checks are also performed with docker compose config in CI.
    root = Path(__file__).resolve().parents[1]
    text = (root / "compose.yaml").read_text()
    python_service = text.split("  fetchino:", 1)[1]
    assert "TELEGRAM_API_ID" not in python_service
    assert "TELEGRAM_API_HASH" not in python_service
    assert "ports:" not in text
    assert "condition: service_healthy" in text
