from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path


class Rejected(Exception):
    pass


class Database:
    def __init__(self, path: Path):
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS users(
          id INTEGER PRIMARY KEY, name TEXT NOT NULL, lang TEXT NOT NULL,
          created REAL NOT NULL, seen REAL NOT NULL, blocked INTEGER DEFAULT 0,
          reachable INTEGER DEFAULT 1, quota INTEGER);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS admins(id INTEGER PRIMARY KEY, role TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS channels(
          id INTEGER PRIMARY KEY, title TEXT NOT NULL, url TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS requests(
          id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, url TEXT NOT NULL,
          service TEXT NOT NULL, created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS jobs(
          id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
          chat_id INTEGER NOT NULL, message_id INTEGER, url TEXT NOT NULL,
          service TEXT NOT NULL, mode TEXT NOT NULL, status TEXT NOT NULL,
          created REAL NOT NULL, finished REAL, bytes INTEGER DEFAULT 0,
          error TEXT, cache_key TEXT, sent INTEGER DEFAULT 0);
        CREATE UNIQUE INDEX IF NOT EXISTS one_active_job ON jobs(user_id)
          WHERE status IN ('queued','running');
        CREATE INDEX IF NOT EXISTS jobs_time ON jobs(created);
        CREATE TABLE IF NOT EXISTS cache(key TEXT PRIMARY KEY, media TEXT NOT NULL, created REAL);
        CREATE TABLE IF NOT EXISTS audit(
          id INTEGER PRIMARY KEY, actor INTEGER, action TEXT, detail TEXT, created REAL);
        CREATE TABLE IF NOT EXISTS campaigns(
          id TEXT PRIMARY KEY, admin_id INTEGER, source_chat INTEGER, source_message INTEGER,
          kind TEXT, status TEXT, created REAL);
        CREATE TABLE IF NOT EXISTS deliveries(
          campaign TEXT, user_id INTEGER, status TEXT DEFAULT 'pending',
          PRIMARY KEY(campaign,user_id));
        """)

    def all(self, sql, params=()):
        return [dict(row) for row in self.conn.execute(sql, params)]

    def one(self, sql, params=()):
        row = self.conn.execute(sql, params).fetchone()
        return dict(row) if row else None

    def execute(self, sql, params=()):
        with self.conn:
            return self.conn.execute(sql, params)

    def touch(self, user_id, name, lang):
        now = time.time()
        self.execute(
            """INSERT INTO users(id,name,lang,created,seen) VALUES(?,?,?,?,?)
          ON CONFLICT(id) DO UPDATE SET name=excluded.name,seen=excluded.seen,reachable=1""",
            (user_id, name[:150], lang, now, now),
        )
        return self.user(user_id)

    def user(self, user_id):
        return self.one("SELECT * FROM users WHERE id=?", (user_id,))

    def quota_used(self, user_id, now=None):
        return self.one(
            """SELECT COUNT(*) n FROM jobs WHERE user_id=? AND created>?
            AND (status IN ('queued','running','success','partial') OR sent>0)""",
            (user_id, (time.time() if now is None else now) - 86400),
        )["n"]

    def setting(self, key, default=None):
        row = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return json.loads(row["value"]) if row else default

    def set(self, key, value):
        self.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, json.dumps(value)))

    def audit(self, actor, action, detail=""):
        self.execute(
            "INSERT INTO audit(actor,action,detail,created) VALUES(?,?,?,?)",
            (actor, action, str(detail)[:500], time.time()),
        )

    def request(self, user_id, url, service):
        key = uuid.uuid4().hex[:16]
        self.execute("DELETE FROM requests WHERE created<?", (time.time() - 3600,))
        self.execute(
            "INSERT INTO requests VALUES(?,?,?,?,?)", (key, user_id, url, service, time.time())
        )
        return key

    def enqueue(self, user_id, chat_id, request_id, mode, limit, quota, cache_key):
        now = time.time()
        # Quotas use a rolling 24-hour window, including reserved queued/running slots.
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            req = self.one(
                "SELECT * FROM requests WHERE id=? AND user_id=? AND created>?",
                (request_id, user_id, now - 3600),
            )
            if not req:
                raise Rejected("expired")
            if self.one(
                "SELECT id FROM jobs WHERE user_id=? AND status IN ('queued','running')", (user_id,)
            ):
                raise Rejected("busy")
            count = self.one("SELECT COUNT(*) n FROM jobs WHERE status IN ('queued','running')")[
                "n"
            ]
            if count >= limit:
                raise Rejected("queue_full")
            used = self.quota_used(user_id, now)
            if used >= quota:
                raise Rejected("quota")
            attempts = self.one(
                "SELECT COUNT(*) n FROM jobs WHERE user_id=? AND created>?", (user_id, now - 60)
            )["n"]
            if attempts >= 5:
                raise Rejected("rate")
            key = uuid.uuid4().hex[:16]
            self.conn.execute(
                """INSERT INTO jobs
              (id,user_id,chat_id,url,service,mode,status,created,cache_key)
              VALUES(?,?,?,?,?,?,'queued',?,?)""",
                (key, user_id, chat_id, req["url"], req["service"], mode, now, cache_key),
            )
        return key

    def claim(self):
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            row = self.one("SELECT * FROM jobs WHERE status='queued' ORDER BY created LIMIT 1")
            if row:
                self.conn.execute("UPDATE jobs SET status='running' WHERE id=?", (row["id"],))
            return row

    def finish(self, key, status, error=None):
        self.execute(
            "UPDATE jobs SET status=?,error=?,finished=? WHERE id=? AND status='running'",
            (status, error, time.time(), key),
        )

    def cancel(self, key, user_id=None):
        sql = "UPDATE jobs SET status='cancelled',finished=? WHERE id=? AND status IN ('queued','running')"
        params = [time.time(), key]
        if user_id is not None:
            sql += " AND user_id=?"
            params.append(user_id)
        return self.execute(sql, params).rowcount

    def recover(self):
        self.execute(
            """UPDATE jobs SET status='interrupted',finished=?,error='restart'
          WHERE status='running'""",
            (time.time(),),
        )
        # A send interrupted after delivery has unknown outcome: do not replay automatically.
        self.execute("UPDATE deliveries SET status='unknown' WHERE status='sending'")
        self.execute("UPDATE campaigns SET status='paused' WHERE status='running'")

    def cache_get(self, key):
        row = self.one(
            "SELECT media FROM cache WHERE key=? AND created>?", (key, time.time() - 30 * 86400)
        )
        return json.loads(row["media"]) if row else None

    def cache_put(self, key, media):
        self.execute("DELETE FROM cache WHERE created<?", (time.time() - 30 * 86400,))
        self.execute(
            "INSERT OR REPLACE INTO cache VALUES(?,?,?)", (key, json.dumps(media), time.time())
        )

    def backup(self, dest):
        with sqlite3.connect(dest) as target:
            self.conn.backup(target)

    def close(self):
        self.conn.close()
