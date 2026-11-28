from __future__ import annotations

import asyncio
import csv
import io
import time
import uuid

from telegram import InlineKeyboardButton as Button
from telegram import InlineKeyboardMarkup as Markup
from telegram.error import Forbidden, NetworkError, TelegramError

from .i18n import bilingual
from .jobs import telegram_call, trim_telegram
from .security import SERVICES


class Admin:
    def __init__(self, config, db, bot):
        self.config, self.db, self.bot = config, db, bot
        self.pending = {}
        self.tasks = {}

    def role(self, uid):
        if uid in self.config.owners:
            return "owner"
        row = self.db.one("SELECT role FROM admins WHERE id=?", (uid,))
        return row["role"] if row else None

    def permitted(self, uid, action):
        role = self.role(uid)
        if role == "owner":
            return True
        if role == "admin":
            return action in {
                "home",
                "stats",
                "users",
                "user",
                "block",
                "user_quota",
                "find_user",
                "reply",
                "channels",
                "channel_add",
                "channel_remove",
                "join_mode",
                "services",
                "service_toggle",
                "settings",
                "setting",
                "toggle",
                "queue",
                "job_cancel",
                "audit",
            }
        if role == "support":
            return action in {"home", "users", "user", "reply", "find_user"}
        return False

    def label(self, uid, fa, en):
        user = self.db.user(uid)
        return bilingual(user["lang"] if user else self.config.language, fa, en)

    async def show(self, update, text, rows=None):
        markup = Markup(rows or [[Button("↩", callback_data="a:home")]])
        if update.callback_query:
            await update.callback_query.edit_message_text(
                trim_telegram(text, 4000), reply_markup=markup
            )
        else:
            await update.effective_message.reply_text(
                trim_telegram(text, 4000), reply_markup=markup
            )

    async def handle(self, update, action="home", arg=""):
        uid = update.effective_user.id

        def t(fa, en):
            return self.label(uid, fa, en)

        if not self.permitted(uid, action):
            await update.effective_message.reply_text(t("دسترسی مجاز نیست.", "Access denied."))
            return
        self.pending.pop(uid, None)
        if action == "home":
            options = [
                ("stats", "📊 آمار", "📊 Statistics"),
                ("users", "👥 کاربران", "👥 Users"),
                ("channels", "📢 عضویت اجباری", "📢 Required channels"),
                ("services", "📥 سرویس‌ها", "📥 Services"),
                ("settings", "⚙ تنظیمات", "⚙ Settings"),
                ("broadcast", "📨 پیام همگانی", "📨 Broadcast copy"),
                ("forward", "↗ فوروارد همگانی", "↗ Broadcast forward"),
                ("campaigns", "📬 وضعیت ارسال‌ها", "📬 Campaigns"),
                ("roles", "🔑 مدیران", "🔑 Administrators"),
                ("backup", "💾 پشتیبان دیتابیس", "💾 Database backup"),
                ("export", "📄 خروجی کاربران", "📄 Export users"),
                ("queue", "⏳ صف", "⏳ Queue"),
                ("audit", "🧾 رویدادهای مدیریت", "🧾 Admin audit"),
            ]
            buttons = [
                Button(t(fa, en), callback_data=f"a:{key}")
                for key, fa, en in options
                if self.permitted(uid, key)
            ]
            await self.show(
                update,
                f"🐙 Fetchino · {self.role(uid)}",
                [buttons[i : i + 2] for i in range(0, len(buttons), 2)],
            )
        elif action == "stats":
            days = int(arg) if arg in {"1", "7", "30"} else 1
            since = time.time() - days * 86400
            users = self.db.one("SELECT COUNT(*) n,SUM(blocked) blocked FROM users")
            active = self.db.one("SELECT COUNT(*) n FROM users WHERE seen>?", (since,))["n"]
            new = self.db.one("SELECT COUNT(*) n FROM users WHERE created>?", (since,))["n"]
            stats = self.db.all(
                "SELECT status,COUNT(*) n,SUM(bytes) bytes FROM jobs WHERE created>? GROUP BY status",
                (since,),
            )
            platforms = self.db.all(
                "SELECT service,COUNT(*) n FROM jobs WHERE created>? GROUP BY service ORDER BY n DESC",
                (since,),
            )
            text = t(
                f"📊 گزارش {days} روز\nکل کاربران: {users['n']}\nفعال: {active} · جدید: {new}\nمسدود: {users['blocked'] or 0}\n",
                f"📊 Last {days} days\nUsers: {users['n']}\nActive: {active} · New: {new}\nBlocked: {users['blocked'] or 0}\n",
            )
            text += "\n" + "\n".join(
                f"{r['status']}: {r['n']} · {(r['bytes'] or 0) / 1048576:.1f} MB" for r in stats
            )
            text += "\n\n" + " · ".join(f"{r['service']}: {r['n']}" for r in platforms)
            await self.show(
                update,
                text,
                [
                    [Button(f"{d}d", callback_data=f"a:stats:{d}") for d in (1, 7, 30)],
                    [Button("↩", callback_data="a:home")],
                ],
            )
        elif action == "users":
            page = max(0, int(arg or 0))
            users = self.db.all(
                "SELECT * FROM users ORDER BY seen DESC LIMIT 10 OFFSET ?", (page * 10,)
            )
            rows = [
                [
                    Button(
                        f"{'🚫 ' if u['blocked'] else ''}{u['id']} · {u['name'][:25]}",
                        callback_data=f"a:user:{u['id']}",
                    )
                ]
                for u in users
            ]
            rows += [
                [Button("⌕ " + t("جستجو با ID", "Find by ID"), callback_data="a:find_user")],
                [
                    Button("◀", callback_data=f"a:users:{max(0, page - 1)}"),
                    Button("▶", callback_data=f"a:users:{page + 1}"),
                ],
                [Button("↩", callback_data="a:home")],
            ]
            await self.show(update, t("کاربران", "Users"), rows)
        elif action == "user":
            u = self.db.user(int(arg))
            if not u:
                await self.show(update, t("کاربر پیدا نشد.", "User not found."))
                return
            n = self.db.one("SELECT COUNT(*) n FROM jobs WHERE user_id=?", (u["id"],))["n"]
            text = f"{u['name']}\nID: {u['id']}\nLanguage: {u['lang']}\nRequests (90d): {n}\nBlocked: {bool(u['blocked'])}\nQuota: {u['quota'] or 'default'}"
            rows = [[Button(t("✉ پیام", "✉ Message"), callback_data=f"a:reply:{u['id']}")]]
            if self.role(uid) != "support":
                rows += [
                    [
                        Button(
                            t("مسدود/آزاد", "Block/unblock"), callback_data=f"a:block:{u['id']}"
                        ),
                        Button(t("سهمیه", "Quota"), callback_data=f"a:user_quota:{u['id']}"),
                    ]
                ]
            rows += [[Button("↩", callback_data="a:users")]]
            await self.show(update, text, rows)
        elif action == "block":
            target = int(arg)
            if self.role(target):
                await self.show(
                    update, t("مدیر را نمی‌توان مسدود کرد.", "Cannot block an administrator.")
                )
                return
            self.db.execute("UPDATE users SET blocked=1-blocked WHERE id=?", (target,))
            if self.db.user(target) and self.db.user(target)["blocked"]:
                self.db.execute(
                    "UPDATE jobs SET status='cancelled',finished=? WHERE user_id=? AND status IN ('queued','running')",
                    (time.time(), target),
                )
            self.db.audit(uid, "block_toggle", target)
            await self.handle(update, "user", str(target))
        elif action == "channels":
            channels = self.db.all("SELECT * FROM channels")
            rows = [
                [Button("✖ " + c["title"][:45], callback_data=f"a:channel_remove:{c['id']}")]
                for c in channels
            ]
            rows += [
                [Button(t("＋ افزودن کانال", "＋ Add channel"), callback_data="a:channel_add")],
                [
                    Button(
                        f"Enabled: {self.db.setting('force_join', True)}",
                        callback_data="a:toggle:force_join",
                    ),
                    Button(
                        f"Mode: {self.db.setting('join_mode', 'all')}", callback_data="a:join_mode"
                    ),
                ],
                [Button("↩", callback_data="a:home")],
            ]
            await self.show(
                update,
                t(
                    "بات باید ادمین کانال باشد. برای حذف، نام کانال را بزن.",
                    "The bot must be a channel administrator. Tap a channel to remove it.",
                ),
                rows,
            )
        elif action == "channel_remove":
            self.db.execute("DELETE FROM channels WHERE id=?", (int(arg),))
            self.db.audit(uid, action, arg)
            await self.handle(update, "channels")
        elif action == "join_mode":
            self.db.set(
                "join_mode", "any" if self.db.setting("join_mode", "all") == "all" else "all"
            )
            self.db.audit(uid, action)
            await self.handle(update, "channels")
        elif action == "services":
            rows = [
                [
                    Button(
                        f"{'✅' if self.db.setting('service:' + s, True) else '⛔'} {s}",
                        callback_data=f"a:service_toggle:{s}",
                    )
                ]
                for s in [*SERVICES, "other"]
            ]
            rows.append([Button("↩", callback_data="a:home")])
            await self.show(update, t("فعال/غیرفعال‌کردن سرویس", "Enable/disable services"), rows)
        elif action == "service_toggle" and arg in {*SERVICES, "other"}:
            self.db.set("service:" + arg, not self.db.setting("service:" + arg, True))
            self.db.audit(uid, action, arg)
            await self.handle(update, "services")
        elif action == "settings":
            rows = [
                [
                    Button(
                        f"Maintenance: {self.db.setting('maintenance', False)}",
                        callback_data="a:toggle:maintenance",
                    )
                ]
            ]
            for key, default in (
                ("daily_quota", self.config.daily_quota),
                ("max_file_mb", self.config.max_file_mb),
                ("max_items", self.config.max_items),
            ):
                rows.append(
                    [
                        Button(
                            f"{key}: {self.db.setting(key, default)}",
                            callback_data=f"a:setting:{key}",
                        )
                    ]
                )
            for key in ("welcome_fa", "welcome_en", "help_fa", "help_en", "caption"):
                rows.append([Button(t("ویرایش ", "Edit ") + key, callback_data=f"a:setting:{key}")])
            rows.append([Button("↩", callback_data="a:home")])
            await self.show(
                update,
                t(
                    f"تنظیمات زنده؛ سقف فایل {self.config.upload_cap_mb} MiB",
                    f"Live settings; file cap {self.config.upload_cap_mb} MiB",
                ),
                rows,
            )
        elif action == "toggle" and arg in {"maintenance", "force_join"}:
            self.db.set(arg, not self.db.setting(arg, arg == "force_join"))
            self.db.audit(uid, action, arg)
            await self.handle(update, "channels" if arg == "force_join" else "settings")
        elif action == "roles":
            admins = self.db.all("SELECT * FROM admins")
            text = (
                "Owners: "
                + ", ".join(map(str, self.config.owners))
                + "\n"
                + "\n".join(f"{a['id']}: {a['role']}" for a in admins)
            )
            await self.show(
                update,
                text,
                [
                    [
                        Button(t("افزودن مدیر", "Add administrator"), callback_data="a:role_add"),
                        Button(
                            t("حذف مدیر", "Remove administrator"), callback_data="a:role_remove"
                        ),
                    ],
                    [Button("↩", callback_data="a:home")],
                ],
            )
        elif action == "queue":
            jobs = self.db.all(
                "SELECT * FROM jobs WHERE status IN ('queued','running') ORDER BY created LIMIT 25"
            )
            rows = [
                [
                    Button(
                        f"✖ {j['user_id']} · {j['service']} · {j['status']}",
                        callback_data=f"a:job_cancel:{j['id']}",
                    )
                ]
                for j in jobs
            ]
            rows += [[Button("↻", callback_data="a:queue"), Button("↩", callback_data="a:home")]]
            await self.show(
                update, t("درخواست‌های فعال؛ برای لغو بزن.", "Active requests; tap to cancel."), rows
            )
        elif action == "job_cancel":
            self.db.cancel(arg)
            self.db.audit(uid, action, arg)
            await self.handle(update, "queue")
        elif action == "audit":
            rows = self.db.all("SELECT actor,action,detail FROM audit ORDER BY id DESC LIMIT 25")
            await self.show(
                update,
                "\n".join(f"{r['actor']} · {r['action']} · {r['detail']}" for r in rows) or "—",
            )
        elif action == "backup":
            path = self.config.data / f"backup-{uuid.uuid4().hex}.sqlite3"
            try:
                self.db.backup(path)
                with path.open("rb") as f:
                    await update.effective_message.reply_document(
                        f, filename="fetchino-backup.sqlite3"
                    )
            finally:
                path.unlink(missing_ok=True)
            self.db.audit(uid, action)
        elif action == "export":
            stream = io.StringIO()
            writer = csv.writer(stream)
            writer.writerow(
                ["id", "name", "language", "blocked", "created_utc_epoch", "last_seen_utc_epoch"]
            )
            for u in self.db.all("SELECT * FROM users"):
                name = u["name"]
                if name.startswith(("=", "+", "-", "@", "\t", "\r")):
                    name = "'" + name
                writer.writerow([u["id"], name, u["lang"], u["blocked"], u["created"], u["seen"]])
            await update.effective_message.reply_document(
                io.BytesIO(stream.getvalue().encode("utf-8-sig")), filename="fetchino-users.csv"
            )
            self.db.audit(uid, action)
        elif action == "campaigns":
            rows = []
            for c in self.db.all("SELECT * FROM campaigns ORDER BY created DESC LIMIT 10"):
                counts = self.db.all(
                    "SELECT status,COUNT(*) n FROM deliveries WHERE campaign=? GROUP BY status",
                    (c["id"],),
                )
                rows.append(
                    [
                        Button(
                            f"{c['status']} · "
                            + " ".join(f"{r['status']}:{r['n']}" for r in counts),
                            callback_data=f"a:campaign_resume:{c['id']}",
                        )
                    ]
                )
                rows.append([Button("✖", callback_data=f"a:campaign_cancel:{c['id']}")])
            rows.append([Button("↩", callback_data="a:home")])
            await self.show(
                update,
                t(
                    "ارسال‌ها؛ برای ادامهٔ ارسال متوقف‌شده بزن.",
                    "Campaigns; tap a paused campaign to resume.",
                ),
                rows,
            )
        elif action in {"campaign_confirm", "campaign_resume", "campaign_cancel"}:
            c = self.db.one("SELECT * FROM campaigns WHERE id=?", (arg,))
            if not c:
                return
            if action == "campaign_cancel":
                self.db.execute("UPDATE campaigns SET status='cancelled' WHERE id=?", (arg,))
            elif c["status"] in {"draft", "paused"}:
                if c["status"] == "draft":
                    self.db.execute(
                        "INSERT OR IGNORE INTO deliveries(campaign,user_id) SELECT ?,id FROM users WHERE blocked=0 AND reachable=1",
                        (arg,),
                    )
                self.db.execute("UPDATE campaigns SET status='running' WHERE id=?", (arg,))
                self.tasks[arg] = asyncio.create_task(self.broadcast(arg))
            self.db.audit(uid, action, arg)
            await self.handle(update, "campaigns")
        elif action in {
            "find_user",
            "reply",
            "user_quota",
            "channel_add",
            "setting",
            "role_add",
            "role_remove",
            "broadcast",
            "forward",
        }:
            prompts = {
                "find_user": ("شناسه عددی کاربر را بفرست.", "Send the numeric user ID."),
                "reply": ("پیام متنی یا رسانه را بفرست.", "Send the text or media message."),
                "user_quota": (
                    "سهمیه ۱ تا ۱۰۰۰۰؛ عدد ۰ برای پیش‌فرض.",
                    "Quota 1–10000; 0 resets to default.",
                ),
                "channel_add": (
                    "آیدی کانال و لینک عضویت در یک خط:\n-1001234567890 https://t.me/+INVITE\nیا\n@channel https://t.me/channel\nبات باید ادمین کانال باشد؛ درخواست عضویت تا تأییدشدن کافی نیست.",
                    "Send channel ID and join URL on one line:\n-1001234567890 https://t.me/+INVITE\nor\n@channel https://t.me/channel\nBot must be an admin. Pending join requests do not count as membership.",
                ),
                "setting": (
                    "مقدار جدید را بفرست؛ متن حداکثر ۱۵۰۰ حرف. /cancel برای خروج.",
                    "Send the new value; text up to 1500 characters. /cancel to exit.",
                ),
                "role_add": (
                    "شناسه و نقش را بفرست:\n123456 admin\nیا\n123456 support",
                    "Send ID and role:\n123456 admin\nor\n123456 support",
                ),
                "role_remove": ("شناسه عددی مدیر را بفرست.", "Send the administrator ID."),
                "broadcast": (
                    "پیام همگانی را بفرست؛ پیش از ارسال، تأیید جداگانه دارد.",
                    "Send the broadcast message; a confirmation follows.",
                ),
                "forward": (
                    "پیامی که باید فوروارد شود را بفرست؛ تأیید جداگانه دارد.",
                    "Send the message to forward; a confirmation follows.",
                ),
            }
            self.pending[uid] = (action, arg, time.time() + 600)
            await self.show(update, t(*prompts[action]))

    async def consume(self, update):
        uid = update.effective_user.id
        pending = self.pending.get(uid)
        if not pending:
            return False
        action, arg, expires = pending
        if expires < time.time() or not self.permitted(uid, action):
            self.pending.pop(uid, None)
            return False
        text = (update.effective_message.text or "").strip()

        def t(fa, en):
            return self.label(uid, fa, en)

        try:
            if action == "find_user":
                self.pending.pop(uid, None)
                await self.handle(update, "user", str(int(text)))
                return True
            if action == "reply":
                await telegram_call(
                    self.bot.copy_message,
                    chat_id=int(arg),
                    from_chat_id=update.effective_chat.id,
                    message_id=update.effective_message.message_id,
                )
            elif action == "user_quota":
                value = int(text)
                if not 0 <= value <= 10000:
                    raise ValueError("0–10000")
                self.db.execute("UPDATE users SET quota=? WHERE id=?", (value or None, int(arg)))
            elif action == "channel_add":
                chat, link = text.split()
                if not link.startswith("https://t.me/") or len(link) > 256:
                    raise ValueError("https://t.me/…")
                target = int(chat) if chat.startswith("-") else chat
                info = await self.bot.get_chat(target)
                if info.type != "channel":
                    raise ValueError("Channel required")
                member = await self.bot.get_chat_member(info.id, self.bot.id)
                if member.status not in {"administrator", "creator"}:
                    raise ValueError("Bot must be an administrator")
                self.db.execute(
                    "INSERT OR REPLACE INTO channels VALUES(?,?,?)",
                    (info.id, info.title or chat, link),
                )
            elif action == "setting":
                bounds = {
                    "daily_quota": (1, 10000),
                    "max_file_mb": (1, self.config.upload_cap_mb),
                    "max_items": (1, 50),
                }
                if arg in bounds:
                    value = int(text)
                    lo, hi = bounds[arg]
                    if not lo <= value <= hi:
                        raise ValueError(f"{lo}–{hi}")
                elif arg in {"welcome_fa", "welcome_en", "help_fa", "help_en", "caption"}:
                    if not text or len(text) > (150 if arg == "caption" else 1500):
                        raise ValueError("Text length")
                    value = text
                else:
                    raise ValueError("Unknown setting")
                self.db.set(arg, value)
            elif action == "role_add":
                target, role = text.split()
                target = int(target)
                if role not in {"admin", "support"} or target <= 0 or target in self.config.owners:
                    raise ValueError("ID role: admin/support")
                self.db.execute("INSERT OR REPLACE INTO admins VALUES(?,?)", (target, role))
            elif action == "role_remove":
                self.db.execute("DELETE FROM admins WHERE id=?", (int(text),))
            elif action in {"broadcast", "forward"}:
                key = uuid.uuid4().hex[:16]
                self.db.execute(
                    "INSERT INTO campaigns VALUES(?,?,?,?,?,?,?)",
                    (
                        key,
                        uid,
                        update.effective_chat.id,
                        update.effective_message.message_id,
                        action,
                        "draft",
                        time.time(),
                    ),
                )
                self.pending.pop(uid, None)
                await self.show(
                    update,
                    t(
                        "پیام دریافت شد. برای ارسال به کاربران تأیید کن.",
                        "Message received. Confirm sending to users.",
                    ),
                    [
                        [
                            Button(
                                t("✅ ارسال", "✅ Send"), callback_data=f"a:campaign_confirm:{key}"
                            ),
                            Button(t("لغو", "Cancel"), callback_data=f"a:campaign_cancel:{key}"),
                        ]
                    ],
                )
                return True
            self.db.audit(uid, action, arg if action == "reply" else text[:200])
            self.pending.pop(uid, None)
            await update.effective_message.reply_text(t("✅ انجام شد. /admin", "✅ Done. /admin"))
        except (ValueError, TelegramError) as exc:
            await update.effective_message.reply_text(
                t(
                    "ورودی یا دسترسی نامعتبر است؛ دوباره تلاش کن: ",
                    "Invalid input or permissions; try again: ",
                )
                + str(exc)[:250]
            )
        return True

    async def broadcast(self, key):
        try:
            c = self.db.one("SELECT * FROM campaigns WHERE id=?", (key,))
            for row in self.db.all(
                "SELECT user_id FROM deliveries WHERE campaign=? AND status='pending'", (key,)
            ):
                if (
                    self.db.one("SELECT status FROM campaigns WHERE id=?", (key,))["status"]
                    != "running"
                ):
                    return
                if not self.permitted(c["admin_id"], "broadcast"):
                    self.db.execute("UPDATE campaigns SET status='paused' WHERE id=?", (key,))
                    return
                uid = row["user_id"]
                user = self.db.user(uid)
                state = "skipped"
                if user and not user["blocked"] and user["reachable"]:
                    self.db.execute(
                        "UPDATE deliveries SET status='sending' WHERE campaign=? AND user_id=?",
                        (key, uid),
                    )
                    try:
                        fn = (
                            self.bot.forward_message
                            if c["kind"] == "forward"
                            else self.bot.copy_message
                        )
                        await telegram_call(
                            fn,
                            chat_id=uid,
                            from_chat_id=c["source_chat"],
                            message_id=c["source_message"],
                        )
                        state = "sent"
                    except Forbidden:
                        state = "blocked"
                        self.db.execute("UPDATE users SET reachable=0 WHERE id=?", (uid,))
                    except NetworkError:
                        state = "unknown"
                    except TelegramError:
                        state = "failed"
                self.db.execute(
                    "UPDATE deliveries SET status=? WHERE campaign=? AND user_id=?",
                    (state, key, uid),
                )
                await asyncio.sleep(0.08)
            self.db.execute(
                "UPDATE campaigns SET status='done' WHERE id=? AND status='running'", (key,)
            )
            with __import__("contextlib").suppress(TelegramError):
                await self.bot.send_message(
                    c["admin_id"], "📬 Fetchino: broadcast finished. /admin"
                )
        finally:
            self.tasks.pop(key, None)

    async def stop(self):
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
