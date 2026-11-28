# Attribution

Fetchino is authored for [iArvin0](https://github.com/iArvin0).

The Instagram downloader in `fetchino/vendor/instagram.py` is adapted from
[Instagram-Downloader-Bot](https://github.com/iArvin0/Instagram-Downloader-Bot).
Only its downloader classes are retained; the original Telegram application and
environment initialization are removed. Its anonymous fallback includes the
third-party public embed service `oginstagram.com`.

`fetchino/vendor/radiojavan.py` and `models.py` are adapted from
[RadioJavan-Downloader-Bot](https://github.com/iArvin0/RadioJavan-Downloader-Bot).
Imports are adjusted for this package. Fetchino does not configure the optional
Radio Javan API credentials; the adapter uses anonymous public-page/CDN resolution.
Original MIT license notices are included next to the modules.

The independent download adapters also draw on the approach in the author's
[SoundCloud](https://github.com/iArvin0/Soundcloud-Downloader-Bot),
[Pinterest](https://github.com/iArvin0/Pinterest-telegram-bot), and
[X/Twitter](https://github.com/iArvin0/Twitter-X-Downloader-Bot) projects.

Runtime dependencies retain their own licenses. FFmpeg and Node.js are installed
from Debian packages in the Docker image; they are not bundled in this source archive.
