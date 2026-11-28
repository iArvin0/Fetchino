import asyncio
import json
import os
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from fetchino.jobs import Jobs, cache_key
from fetchino.worker import run


def spec(service="youtube", mode="auto"):
    return {
        "url": "https://www.youtube.com/watch?v=example",
        "service": service,
        "mode": mode,
        "max_file_mb": 1,
        "max_items": 2,
    }


def test_worker_manifest_filters_nonmedia_and_caps_count(tmp_path):
    for name in ("1.mp4", "2.mp4", "3.mp4", "secret.txt", "unfinished.mp4.part"):
        (tmp_path / name).write_bytes(b"test")
    with patch("fetchino.worker.ytdlp", return_value="Title"):
        result = run(spec(), tmp_path)
    assert result["files"] == ["1.mp4", "2.mp4"]
    assert result["skipped"] == 1
    assert result["caption"] == "Title"


def test_oversized_output_is_not_returned(tmp_path):
    (tmp_path / "large.mp4").write_bytes(b"x" * (1024 * 1024 + 1))
    with patch("fetchino.worker.ytdlp", return_value="Title"):
        result = run(spec(), tmp_path)
    assert result == {"error": "too_large", "size_bytes": 1024 * 1024 + 1}


def test_twitter_photo_only_keeps_gallery_result(tmp_path):
    def gallery(*args, **kwargs):
        (tmp_path / "photo.jpg").write_bytes(b"photo")

    with (
        patch("fetchino.worker.ytdlp", side_effect=ValueError("no video")),
        patch("fetchino.worker.gallery", side_effect=gallery),
    ):
        result = run(spec("twitter"), tmp_path)
    assert result["files"] == ["photo.jpg"]


def test_worker_process_starts_without_token_and_rejects_file_url(tmp_path):
    request = spec()
    request["url"] = "file:///etc/passwd"
    (tmp_path / "request.json").write_text(json.dumps(request))
    env = {k: v for k, v in os.environ.items() if k != "BOT_TOKEN"}
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
    proc = subprocess.run(
        [sys.executable, "-m", "fetchino.worker", str(tmp_path)],
        env=env,
        capture_output=True,
        timeout=20,
    )
    assert proc.returncode == 0, proc.stderr.decode(errors="replace")
    assert json.loads((tmp_path / "result.json").read_text())["error"] == "unavailable"


def test_worker_failure_cleans_job_directory(config, db, bot):
    req = db.request(2, "https://youtu.be/example", "youtube")
    key = db.enqueue(
        2, 2, req, "auto", 50, 20, cache_key("https://youtu.be/example", "auto", 49, 10)
    )
    row = db.claim()
    jobs = Jobs(config, db, bot, AsyncMock(return_value=True))
    jobs.download = AsyncMock(return_value={"error": "unavailable"})
    asyncio.run(jobs.process(row))
    assert not (jobs.root / key).exists()
    assert db.one("SELECT status FROM jobs WHERE id=?", (key,))["status"] == "failed"


def test_invalid_worker_path_never_uploaded(config, db, bot):
    req = db.request(2, "https://youtu.be/example", "youtube")
    key = db.enqueue(2, 2, req, "auto", 50, 20, "x")
    row = db.claim()
    jobs = Jobs(config, db, bot, AsyncMock(return_value=True))
    jobs.download = AsyncMock(return_value={"files": ["../../fetchino.sqlite3"]})
    with pytest.raises(ValueError, match="Unsafe"):
        asyncio.run(jobs.process(row))
    bot.send_document.assert_not_awaited()
    assert not (jobs.root / key).exists()


def test_real_worker_process_is_terminated_on_timeout(config, db, bot, monkeypatch):
    request = db.request(2, "https://youtu.be/example", "youtube")
    key = db.enqueue(2, 2, request, "auto", 50, 20, "x")
    db.claim()
    jobs = Jobs(replace(config, timeout=1), db, bot, AsyncMock(return_value=True))
    directory = jobs.root / key
    directory.mkdir()
    original = asyncio.create_subprocess_exec
    processes = []

    async def spawn(*args, **kwargs):
        if len(args) > 2 and args[1:3] == ("-m", "fetchino.worker"):
            process = await original(sys.executable, "-c", "import time; time.sleep(30)", **kwargs)
            processes.append(process)
            return process
        return await original(*args, **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    started = time.monotonic()
    result = asyncio.run(jobs.download(key, directory))
    assert time.monotonic() - started < 10
    assert result == {"error": "timeout"}
    assert processes[0].returncode is not None
    assert jobs.processes == {}
