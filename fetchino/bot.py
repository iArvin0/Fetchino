from __future__ import annotations

import logging
import re
import time

from telegram import BotCommand
from telegram import InlineKeyboardButton as Button
from telegram import InlineKeyboardMarkup as Markup
from telegram.error import NetworkError, TelegramError
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler, filters

from .admin import Admin
from .db import Database, Rejected
from .i18n import bilingual, tr
from .jobs import Jobs, cache_key
from .runtime import download_proxy
from .security import SERVICES, normalize_url, service_for

log = logging.getLogger(__name__)
MODES = {"auto", "360", "720", "1080", "audio", "audio96", "cover", "subs", "playlist"}


class Fetchino:
    def __init__(self, config):
        self.config = config
        self.db = Database(config.data / "fetchino.sqlite3")
        self.admin = None
        self.jobs = None
        self.support = {}
        self.last_support = {}
        self.last_message = {}
        self.bot = None

    def language(self, uid):
        user = self.db.user(uid)
        return user["lang"] if user else self.config.language

    def touch(self, update):
        if (
            not update.effective_user
            or not update.effective_chat
            or update.effective_chat.type != "private"
        ):
            return None
        u = update.effective_user
        return self.db.touch(u.id, u.full_name, self.config.language)

    async def allowed(self, update, *, downloads=False):
        user = self.touch(update)
        if not user:
            return False
        if user["blocked"]:
            await update.effective_message.reply_text(tr(user["lang"], "blocked"))
            return False
        if downloads and self.db.setting("maintenance", False):
            await update.effective_message.reply_text(tr(user["lang"], "maintenance"))
            return False
        return True

    async def membership(self, uid, *, strict=False):
        if self.admin.role(uid) or not self.db.setting("force_join", True):
            return True
        channels = self.db.all("SELECT * FROM channels")
        if not channels:
            return True
        states = []
        errors = []
        for channel in channels:
            try:
                member = await self.bot.get_chat_member(channel["id"], uid)
                states.append(
                    member.status in {"creator", "administrator", "member"}
                    or (member.status == "restricted" and member.is_member)
                )
            except TelegramError as exc:
                errors.append(exc)
                states.append(False)
        result = any(states) if self.db.setting("join_mode", "all") == "any" else all(states)
        if strict and errors and not result:
            raise errors[0]
        return result

    async def join_gate(self, update):
        uid = update.effective_user.id
        lang = self.language(uid)
        try:
            if await self.membership(uid, strict=True):
                return True
            key = "join"
        except TelegramError:
            key = "join_error"
        channels = self.db.all("SELECT * FROM channels")
        rows = [[Button(c["title"], url=c["url"])] for c in channels]
        rows.append([Button(tr(lang, "check"), callback_data="join")])
        text = tr(lang, key)
        if self.db.setting("join_mode", "all") == "any":
            text += bilingual(
                lang, "\nعضویت در یکی از کانال‌ها کافی است.", "\nJoining any one channel is enough."
            )
        await update.effective_message.reply_text(text, reply_markup=Markup(rows))
        return False

    def home_keyboard(self, uid):
        lang = self.language(uid)

        def t(fa, en):
            return bilingual(lang, fa, en)

        rows = [
            [
                Button(t("📥 سرویس‌ها", "📥 Services"), callback_data="services"),
                Button(t("📊 حساب من", "📊 My account"), callback_data="status"),
            ],
            [
                Button("🌐 فارسی / English", callback_data="language"),
                Button(t("راهنما", "Help"), callback_data="help"),
            ],
            [Button(t("✉ پشتیبانی", "✉ Support"), callback_data="support")],
        ]
        if self.admin.role(uid):
            rows.append([Button(t("⚙ مدیریت", "⚙ Administration"), callback_data="a:home")])
        return Markup(rows)

    async def start(self, update, context):
        if not await self.allowed(update):
            return
        uid = update.effective_user.id
        self.admin.pending.pop(uid, None)
        self.support.pop(uid, None)
        lang = self.language(uid)
        text = self.db.setting("welcome_" + lang, tr(lang, "welcome"))
        await update.effective_message.reply_text(text, reply_markup=self.home_keyboard(uid))
        await self.join_gate(update)

    async def help(self, update, context):
        if not await self.allowed(update):
            return
        lang = self.language(update.effective_user.id)
        await update.effective_message.reply_text(self.db.setting("help_" + lang, tr(lang, "help")))

    async def languages(self, update, context):
        if await self.allowed(update):
            await update.effective_message.reply_text(
                "🌐 زبان / Language",
                reply_markup=Markup(
                    [
                        [
                            Button("فارسی", callback_data="lang:fa"),
                            Button("English", callback_data="lang:en"),
                        ]
                    ]
                ),
            )

    async def status(self, update, context):
        if not await self.allowed(update):
            return
        uid = update.effective_user.id
        user = self.db.user(uid)
        quota = user["quota"] or self.db.setting("daily_quota", self.config.daily_quota)
        used = self.db.quota_used(uid)
        current = self.db.one(
            "SELECT * FROM jobs WHERE user_id=? AND status IN ('queued','running')", (uid,)
        )
        text = bilingual(
            user["lang"],
            f"👤 شناسه: {uid}\nسهمیهٔ ۲۴ ساعته: {used}/{quota}\n",
            f"👤 ID: {uid}\nRolling 24h quota: {used}/{quota}\n",
        )
        if current:
            text += f"{current['service']} · {current['status']}\n/cancel"
        recent = self.db.all(
            "SELECT service,status FROM jobs WHERE user_id=? ORDER BY created DESC LIMIT 5", (uid,)
        )
        text += "\n\n" + "\n".join(f"{r['service']} · {r['status']}" for r in recent)
        await update.effective_message.reply_text(text)

    async def cancel(self, update, context):
        if not self.touch(update):
            return
        uid = update.effective_user.id
        self.admin.pending.pop(uid, None)
        self.support.pop(uid, None)
        row = self.db.one(
            "SELECT id FROM jobs WHERE user_id=? AND status IN ('queued','running')", (uid,)
        )
        if row:
            self.db.cancel(row["id"], uid)
        await update.effective_message.reply_text(tr(self.language(uid), "cancelled"))

    async def admin_command(self, update, context):
        if await self.allowed(update):
            await self.admin.handle(update)

    async def support_command(self, update, context):
        if not await self.allowed(update):
            return
        uid = update.effective_user.id
        self.admin.pending.pop(uid, None)
        self.support[uid] = time.time() + 600
        await update.effective_message.reply_text(tr(self.language(uid), "support"))

    async def privacy(self, update, context):
        if self.touch(update):
            await update.effective_message.reply_text(
                tr(self.language(update.effective_user.id), "privacy")
            )

    async def delete_me(self, update, context):
        if not self.touch(update):
            return
        uid = update.effective_user.id
        lang = self.language(uid)
        await update.effective_message.reply_text(
            bilingual(
                lang,
                "حذف دادهٔ حساب و سابقه؟ وضعیت مسدودی و سهمیهٔ ۲۴ ساعته برای جلوگیری از دورزدن حفظ می‌شود.",
                "Delete account details and history? Blocks and the last 24h quota records remain to prevent evasion.",
            ),
            reply_markup=Markup(
                [[Button(bilingual(lang, "حذف", "Delete"), callback_data="delete_confirm")]]
            ),
        )

    async def text(self, update, context):
        if not await self.allowed(update):
            return
        uid = update.effective_user.id
        lang = self.language(uid)
        if await self.admin.consume(update):
            return
        if self.support.get(uid, 0) > time.time():
            if time.time() - self.last_support.get(uid, 0) < 60:
                await update.effective_message.reply_text(tr(lang, "rate"))
                return
            self.last_support[uid] = time.time()
            self.support.pop(uid, None)
            targets = set(self.config.owners) | {
                r["id"] for r in self.db.all("SELECT id FROM admins WHERE role='support'")
            }
            sent = False
            for target in targets:
                try:
                    await self.bot.send_message(
                        target,
                        f"✉ Support · {uid}",
                        reply_markup=Markup(
                            [[Button("Reply / پاسخ", callback_data=f"a:reply:{uid}")]]
                        ),
                    )
                    await self.bot.copy_message(
                        target, update.effective_chat.id, update.effective_message.message_id
                    )
                    sent = True
                except TelegramError:
                    log.info("Support recipient unavailable: %s", target)
            await update.effective_message.reply_text(
                tr(lang, "support_sent" if sent else "unavailable")
            )
            return
        if not update.effective_message.text:
            await update.effective_message.reply_text(tr(lang, "invalid_url"))
            return
        if time.monotonic() - self.last_message.get(uid, 0) < 2:
            return
        self.last_message[uid] = time.monotonic()
        if not await self.allowed(update, downloads=True) or not await self.join_gate(update):
            return
        match = re.search(r"https?://[^\s<>]+", update.effective_message.text)
        try:
            url = normalize_url(match.group().rstrip(".,!?;:)]}")) if match else None
            if not url:
                raise ValueError()
        except ValueError:
            await update.effective_message.reply_text(tr(lang, "invalid_url"))
            return
        service = service_for(url)
        if not self.db.setting("service:" + service, True):
            await update.effective_message.reply_text(tr(lang, "disabled"))
            return
        key = self.db.request(uid, url, service)
        buttons = [[Button(tr(lang, "auto"), callback_data=f"dl:{key}:auto")]]
        if service == "soundcloud":
            buttons.append([Button(tr(lang, "cover"), callback_data=f"dl:{key}:cover")])
        elif service not in {"radiojavan", "pinterest", "instagram"}:
            buttons += [
                [Button(f"{h}p", callback_data=f"dl:{key}:{h}") for h in (360, 720, 1080)],
                [
                    Button(tr(lang, "audio"), callback_data=f"dl:{key}:audio"),
                    Button(tr(lang, "cover"), callback_data=f"dl:{key}:cover"),
                ],
            ]
        if service not in {"radiojavan", "pinterest", "instagram"}:
            buttons.append([Button(tr(lang, "audio96"), callback_data=f"dl:{key}:audio96")])
        if service in {"youtube", "soundcloud", "other"}:
            buttons.append([Button(tr(lang, "playlist"), callback_data=f"dl:{key}:playlist")])
        if service in {"youtube", "other", "vimeo"}:
            buttons.append([Button(tr(lang, "subs"), callback_data=f"dl:{key}:subs")])
        await update.effective_message.reply_text(
            f"{service}\n{tr(lang, 'choose')}", reply_markup=Markup(buttons)
        )

    async def callback(self, update, context):
        query = update.callback_query
        await query.answer()
        if not await self.allowed(update):
            return
        uid = update.effective_user.id
        lang = self.language(uid)
        data = query.data or ""
        if data.startswith("a:"):
            parts = data.split(":", 2)
            await self.admin.handle(update, parts[1], parts[2] if len(parts) > 2 else "")
        elif data.startswith("lang:") and data[5:] in {"fa", "en"}:
            self.db.execute("UPDATE users SET lang=? WHERE id=?", (data[5:], uid))
            await query.edit_message_text(
                tr(data[5:], "saved"), reply_markup=self.home_keyboard(uid)
            )
        elif data == "join":
            if await self.join_gate(update):
                await update.effective_message.reply_text(tr(lang, "joined"))
        elif data == "language":
            await self.languages(update, context)
        elif data == "help":
            await self.help(update, context)
        elif data == "status":
            await self.status(update, context)
        elif data == "support":
            await self.support_command(update, context)
        elif data == "services":
            text = "🐙 Fetchino\n" + "\n".join(
                s for s in SERVICES if self.db.setting("service:" + s, True)
            )
            text += bilingual(
                lang,
                "\n\nپشتیبانی به نوع لینک و دسترسی عمومی بستگی دارد.",
                "\n\nSupport depends on the URL and public availability.",
            )
            await update.effective_message.reply_text(text)
        elif data.startswith("cancel:"):
            self.db.cancel(data.split(":", 1)[1], uid)
            await update.effective_message.reply_text(tr(lang, "cancelled"))
        elif data == "delete_confirm":
            if self.admin.role(uid):
                await update.effective_message.reply_text(
                    bilingual(
                        lang,
                        "حذف حساب مدیر از این مسیر مجاز نیست.",
                        "Administrator accounts cannot be removed here.",
                    )
                )
                return
            self.db.execute(
                "UPDATE jobs SET status='cancelled',finished=? WHERE user_id=? AND status IN ('queued','running')",
                (time.time(), uid),
            )
            self.db.execute(
                "UPDATE users SET name='',lang=?,reachable=0 WHERE id=?",
                (self.config.language, uid),
            )
            self.db.execute(
                "DELETE FROM jobs WHERE user_id=? AND created<?", (uid, time.time() - 86400)
            )
            self.db.execute("UPDATE jobs SET url='',cache_key=NULL WHERE user_id=?", (uid,))
            self.db.execute("DELETE FROM requests WHERE user_id=?", (uid,))
            self.db.execute("DELETE FROM deliveries WHERE user_id=?", (uid,))
            await query.edit_message_text(tr(lang, "saved"))
        elif data.startswith("dl:"):
            if len(data.split(":")) != 3:
                return
            _, key, mode = data.split(":", 2)
            if (
                mode not in MODES
                or not await self.allowed(update, downloads=True)
                or not await self.join_gate(update)
            ):
                return
            req = self.db.one("SELECT * FROM requests WHERE id=? AND user_id=?", (key, uid))
            if not req:
                await update.effective_message.reply_text(tr(lang, "expired"))
                return
            if not self.db.setting("service:" + req["service"], True):
                await update.effective_message.reply_text(tr(lang, "disabled"))
                return
            max_file = self.db.setting("max_file_mb", self.config.max_file_mb)
            max_items = self.db.setting("max_items", self.config.max_items)
            quota = self.db.user(uid)["quota"] or self.db.setting(
                "daily_quota", self.config.daily_quota
            )
            try:
                job = self.db.enqueue(
                    uid,
                    update.effective_chat.id,
                    key,
                    mode,
                    self.config.queue_limit,
                    quota,
                    cache_key(req["url"], mode, max_file, max_items),
                )
            except Rejected as exc:
                await update.effective_message.reply_text(tr(lang, str(exc)))
                return
            self.db.execute(
                "UPDATE jobs SET message_id=? WHERE id=?",
                (update.effective_message.message_id, job),
            )
            await query.edit_message_text(
                tr(lang, "queued"),
                reply_markup=Markup([[Button("✖", callback_data=f"cancel:{job}")]]),
            )

    async def post_init(self, application):
        self.bot = application.bot
        mode = "local" if self.config.local_api else "cloud"
        if self.db.setting("api_mode") != mode:
            self.db.set("max_file_mb", min(self.config.max_file_mb, self.config.upload_cap_mb))
            self.db.set("api_mode", mode)
            self.db.execute("DELETE FROM cache")
        # Cached Telegram file IDs are scoped to a particular bot identity.
        identity = str(self.bot.id)
        if self.db.setting("bot_id") != identity:
            self.db.execute("DELETE FROM cache")
            self.db.set("bot_id", identity)
        self.admin = Admin(self.config, self.db, self.bot)
        self.jobs = Jobs(self.config, self.db, self.bot, self.membership)
        await self.bot.set_my_commands(
            [
                BotCommand("start", "Start / شروع"),
                BotCommand("help", "Help / راهنما"),
                BotCommand("language", "Language / زبان"),
                BotCommand("status", "Account / حساب"),
                BotCommand("cancel", "Cancel / لغو"),
                BotCommand("support", "Support / پشتیبانی"),
                BotCommand("privacy", "Privacy / حریم خصوصی"),
                BotCommand("admin", "Administration / مدیریت"),
            ]
        )
        await self.jobs.start()

    async def post_stop(self, application):
        if self.jobs:
            await self.jobs.stop()
        if self.admin:
            await self.admin.stop()

    async def post_shutdown(self, application):
        self.db.close()

    async def error(self, update, context):
        log.error("Telegram handler failed", exc_info=context.error)
        if update and update.effective_message:
            try:
                lang = (
                    self.language(update.effective_user.id)
                    if update.effective_user
                    else self.config.language
                )
                await update.effective_message.reply_text(
                    tr(
                        lang,
                        "network" if isinstance(context.error, NetworkError) else "unavailable",
                    )
                )
            except TelegramError:
                pass

    def application(self):
        builder = (
            Application.builder()
            .token(self.config.token)
            .concurrent_updates(False)
            .post_init(self.post_init)
            .post_stop(self.post_stop)
            .post_shutdown(self.post_shutdown)
        )
        if self.config.local_api:
            from telegram.request import HTTPXRequest

            # Loopback/container API traffic must never pass through the VPN proxy.
            builder = (
                builder.base_url(self.config.api_url + "/bot")
                .base_file_url(self.config.api_url + "/file/bot")
                .local_mode(True)
                .request(
                    HTTPXRequest(
                        connection_pool_size=16,
                        connect_timeout=30,
                        read_timeout=120,
                        write_timeout=3600,
                        media_write_timeout=3600,
                        httpx_kwargs={"trust_env": False},
                    )
                )
                .get_updates_request(
                    HTTPXRequest(
                        connect_timeout=30, read_timeout=60, httpx_kwargs={"trust_env": False}
                    )
                )
            )
        else:
            proxy = download_proxy("TELEGRAM_PROXY") or None
            builder = (
                builder.proxy(proxy)
                .get_updates_proxy(proxy)
                .connection_pool_size(16)
                .connect_timeout(30)
                .read_timeout(30)
                .get_updates_connect_timeout(30)
                .get_updates_read_timeout(40)
            )
        app = builder.build()
        for name, fn in {
            "start": self.start,
            "help": self.help,
            "language": self.languages,
            "status": self.status,
            "cancel": self.cancel,
            "admin": self.admin_command,
            "support": self.support_command,
            "privacy": self.privacy,
            "delete_me": self.delete_me,
        }.items():
            app.add_handler(CommandHandler(name, fn))
        app.add_handler(CallbackQueryHandler(self.callback))
        app.add_handler(MessageHandler(filters.ChatType.PRIVATE & ~filters.COMMAND, self.text))
        app.add_error_handler(self.error)
        return app
