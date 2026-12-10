#!/usr/bin/env python3
"""Zero-dependency email OTP authentication and cloud watchlist sync server for VentureAtlas.

Runs behind Nginx at /api/user/* on 127.0.0.1:8531 using Python 3 stdlib + SQLite + Resend HTTP API.
"""
import argparse
import contextlib
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent
DEFAULT_DB = Path(os.environ.get("ATLAS_AUTH_DB", "/var/lib/atlas-auth/users.sqlite3"))
COOKIE_NAME = "atlas_session"
SESSION_DAYS = 30
OTP_TTL_SECONDS = 600
OTP_COOLDOWN_SECONDS = 60
OTP_MAX_ATTEMPTS = 5
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    last_login_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS login_codes(
    email TEXT PRIMARY KEY,
    code_hash TEXT NOT NULL,
    salt TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    sent_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions(
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS watchlist(
    user_id INTEGER NOT NULL,
    project_id TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(user_id, project_id),
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS user_feedback(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL DEFAULT '',
    page_view TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_watchlist_user ON watchlist(user_id);
"""


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hash_secret(value, salt=""):
    return hashlib.sha256((salt + ":" + value).encode("utf-8")).hexdigest()


def ensure_auth_schema(db):
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript(SCHEMA)
    cols = {r[1] for r in db.execute("PRAGMA table_info(users)").fetchall()}
    if "display_name" not in cols:
        db.execute("ALTER TABLE users ADD COLUMN display_name TEXT NOT NULL DEFAULT ''")
    db.commit()


def send_otp_via_resend(email, code, api_key=None, from_addr=None):
    """Send 6-digit login OTP email via Resend REST API."""
    key = (api_key or os.environ.get("RESEND_API_KEY") or "").strip()
    sender = (from_addr or os.environ.get("RESEND_FROM") or "投迹 Venture Atlas <noreply@zhang.sarl>").strip()
    if not key:
        raise RuntimeError("服务端尚未配置 RESEND_API_KEY")

    html_body = (
        '<div style="font-family:-apple-system,BlinkMacSystemFont,Segoe UI,sans-serif;max-width:460px;margin:0 auto;padding:24px;color:#111">'
        '<h2 style="margin:0 0 12px;font-size:18px">投迹 Venture Atlas 登录验证码</h2>'
        '<p style="color:#444;font-size:14px;line-height:1.6">你的 6 位登录验证码如下（10 分钟内有效）：</p>'
        f'<div style="font-size:28px;font-weight:700;letter-spacing:6px;padding:14px 18px;background:#f5f5f5;border-radius:8px;text-align:center;margin:16px 0">{code}</div>'
        '<p style="color:#888;font-size:12px">如非本人操作请忽略此邮件。</p>'
        '</div>'
    )
    payload = json.dumps({
        "from": sender,
        "to": [email],
        "subject": f"【投迹】登录验证码：{code}",
        "html": html_body,
        "text": f"投迹 Venture Atlas 登录验证码：{code}（10 分钟内有效）。如非本人操作请忽略。",
    }).encode("utf-8")

    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "User-Agent": "VentureAtlas-Auth/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:200]
        raise RuntimeError(f"Resend 发信失败 ({exc.code}): {detail}") from exc


class AuthStore:
    """Thread-safe SQLite-backed store for OTP login, sessions, and cloud watchlist."""

    def __init__(self, db_path, send_fn=None):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.send_fn = send_fn or send_otp_via_resend
        self._lock = threading.Lock()
        self._ip_hits = {}
        with self._connect() as db:
            ensure_auth_schema(db)

    @contextlib.contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _check_ip_rate(self, client_ip):
        now = int(time.time())
        with self._lock:
            hits = [t for t in self._ip_hits.get(client_ip, []) if now - t < 3600]
            if len(hits) >= 12:
                return False
            hits.append(now)
            self._ip_hits[client_ip] = hits
            return True

    def request_code(self, email_raw, client_ip="unknown"):
        email = (email_raw or "").strip().lower()
        if not EMAIL_RE.fullmatch(email) or len(email) > 120:
            raise ValueError("请输入有效的邮箱地址")
        if not self._check_ip_rate(client_ip):
            raise RuntimeError("请求过于频繁，请稍后再试")

        now = int(time.time())
        with self._connect() as db:
            row = db.execute("SELECT sent_at FROM login_codes WHERE email=?", (email,)).fetchone()
            if row and (now - int(row["sent_at"])) < OTP_COOLDOWN_SECONDS:
                wait_s = OTP_COOLDOWN_SECONDS - (now - int(row["sent_at"]))
                raise ValueError(f"发送太频繁，请 {wait_s} 秒后重试")

            code = f"{secrets.randbelow(1000000):06d}"
            salt = secrets.token_hex(12)
            code_hash = _hash_secret(code, salt)
            db.execute(
                """INSERT INTO login_codes(email, code_hash, salt, expires_at, attempts, sent_at)
                   VALUES(?,?,?,?,0,?)
                   ON CONFLICT(email) DO UPDATE SET
                     code_hash=excluded.code_hash, salt=excluded.salt,
                     expires_at=excluded.expires_at, attempts=0, sent_at=excluded.sent_at""",
                (email, code_hash, salt, now + OTP_TTL_SECONDS, now),
            )
        self.send_fn(email, code)
        return {"ok": True, "email": email, "expires_in": OTP_TTL_SECONDS}

    def verify_code(self, email_raw, code_raw):
        email = (email_raw or "").strip().lower()
        code = re.sub(r"\s+", "", str(code_raw or ""))
        if not EMAIL_RE.fullmatch(email) or not re.fullmatch(r"\d{6}", code):
            raise ValueError("邮箱或 6 位验证码格式不正确")

        now = int(time.time())
        ts = now_iso()
        with self._connect() as db:
            row = db.execute(
                "SELECT code_hash, salt, expires_at, attempts FROM login_codes WHERE email=?",
                (email,),
            ).fetchone()
            if not row:
                raise ValueError("请先获取验证码")
            if now > int(row["expires_at"]):
                db.execute("DELETE FROM login_codes WHERE email=?", (email,))
                raise ValueError("验证码已过期，请重新获取")
            if int(row["attempts"]) >= OTP_MAX_ATTEMPTS:
                db.execute("DELETE FROM login_codes WHERE email=?", (email,))
                raise ValueError("错误次数过多，请重新获取验证码")

            expected = row["code_hash"]
            actual = _hash_secret(code, row["salt"])
            if not hmac.compare_digest(expected, actual):
                db.execute("UPDATE login_codes SET attempts=attempts+1 WHERE email=?", (email,))
                raise ValueError("验证码不正确")

            db.execute("DELETE FROM login_codes WHERE email=?", (email,))
            u = db.execute("SELECT id, email, display_name FROM users WHERE email=?", (email,)).fetchone()
            if u:
                user_id = int(u["id"])
                display_name = u["display_name"] or ""
                db.execute("UPDATE users SET last_login_at=? WHERE id=?", (ts, user_id))
            else:
                cur = db.execute(
                    "INSERT INTO users(email, display_name, created_at, last_login_at) VALUES(?,?,?,?)",
                    (email, "", ts, ts),
                )
                user_id = int(cur.lastrowid)
                display_name = ""

            raw_token = secrets.token_urlsafe(32)
            tok_hash = _hash_secret(raw_token, "session")
            exp_ts = int((datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)).timestamp())
            db.execute(
                "INSERT INTO sessions(token_hash, user_id, expires_at, created_at) VALUES(?,?,?,?)",
                (tok_hash, user_id, exp_ts, ts),
            )
            wl = self._load_watchlist(db, user_id)
        return raw_token, {"authenticated": True, "email": email, "display_name": display_name, "watchlist": wl}

    def get_session_user(self, raw_token):
        if not raw_token:
            return None
        tok_hash = _hash_secret(raw_token, "session")
        now = int(time.time())
        with self._connect() as db:
            row = db.execute(
                """SELECT u.id, u.email, u.display_name, s.expires_at
                   FROM sessions s JOIN users u ON u.id = s.user_id
                   WHERE s.token_hash=?""",
                (tok_hash,),
            ).fetchone()
            if not row:
                return None
            if now > int(row["expires_at"]):
                db.execute("DELETE FROM sessions WHERE token_hash=?", (tok_hash,))
                return None
            wl = self._load_watchlist(db, int(row["id"]))
            return {
                "user_id": int(row["id"]),
                "email": row["email"],
                "display_name": row["display_name"] or "",
                "watchlist": wl,
            }

    def update_profile(self, user_id, display_name):
        name = re.sub(r"\s+", " ", str(display_name or "")).strip()
        if len(name) > 24:
            raise ValueError("名称请控制在 24 字以内")
        with self._connect() as db:
            db.execute("UPDATE users SET display_name=? WHERE id=?", (name, user_id))
        return {"ok": True, "display_name": name}

    def logout(self, raw_token):
        if not raw_token:
            return
        tok_hash = _hash_secret(raw_token, "session")
        with self._connect() as db:
            db.execute("DELETE FROM sessions WHERE token_hash=?", (tok_hash,))

    def _load_watchlist(self, db, user_id):
        rows = db.execute(
            "SELECT project_id, note, updated_at FROM watchlist WHERE user_id=? ORDER BY updated_at DESC",
            (user_id,),
        ).fetchall()
        return {
            r["project_id"]: {"watched": True, "note": r["note"], "updated_at": r["updated_at"]}
            for r in rows
        }

    def upsert_watch(self, user_id, project_id, watched, note=""):
        pid = (project_id or "").strip()
        if not pid or len(pid) > 120:
            raise ValueError("无效的 project_id")
        clean_note = str(note or "")[:1000]
        ts = now_iso()
        with self._connect() as db:
            if watched:
                db.execute(
                    """INSERT INTO watchlist(user_id, project_id, note, updated_at) VALUES(?,?,?,?)
                       ON CONFLICT(user_id, project_id) DO UPDATE SET note=excluded.note, updated_at=excluded.updated_at""",
                    (user_id, pid, clean_note, ts),
                )
            else:
                db.execute("DELETE FROM watchlist WHERE user_id=? AND project_id=?", (user_id, pid))
            return self._load_watchlist(db, user_id)

    def merge_watchlist(self, user_id, items):
        ts = now_iso()
        with self._connect() as db:
            for item in (items or [])[:500]:
                if not isinstance(item, dict) or not item.get("watched"):
                    continue
                pid = (item.get("project_id") or "").strip()
                if not pid or len(pid) > 120:
                    continue
                note = str(item.get("note") or "")[:1000]
                db.execute(
                    """INSERT INTO watchlist(user_id, project_id, note, updated_at) VALUES(?,?,?,?)
                       ON CONFLICT(user_id, project_id) DO UPDATE SET
                         note=CASE WHEN watchlist.note='' THEN excluded.note ELSE watchlist.note END,
                         updated_at=excluded.updated_at""",
                    (user_id, pid, note, ts),
                )
            return self._load_watchlist(db, user_id)

    def add_feedback(self, message, email="", page_view="", client_ip="unknown"):
        msg = (message or "").strip()
        if len(msg) < 2 or len(msg) > 2000:
            raise ValueError("反馈内容需在 2–2000 字之间")
        if not self._check_ip_rate("fb:" + client_ip):
            raise RuntimeError("提交太频繁，请稍后再试")
        clean_email = (email or "").strip()[:120]
        clean_view = (page_view or "").strip()[:40]
        ts = now_iso()
        with self._connect() as db:
            cur = db.execute(
                "INSERT INTO user_feedback(email, page_view, message, status, created_at) VALUES(?,?,?,'new',?)",
                (clean_email, clean_view, msg, ts),
            )
            return {"ok": True, "id": int(cur.lastrowid), "created_at": ts}


def create_auth_server(db_path, host="127.0.0.1", port=8531, send_fn=None, secure_cookie=True):
    store = AuthStore(db_path, send_fn=send_fn)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def _client_ip(self):
            fwd = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
            return fwd or (self.client_address[0] if self.client_address else "unknown")

        def _session_token(self):
            raw = self.headers.get("Cookie") or ""
            if not raw:
                return ""
            ck = SimpleCookie()
            try:
                ck.load(raw)
            except Exception:
                return ""
            m = ck.get(COOKIE_NAME)
            return m.value if m else ""

        def _read_json(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 262144:
                return {}
            body = self.rfile.read(length).decode("utf-8", "replace")
            return json.loads(body) if body.strip() else {}

        def _send_json(self, code, data, cookie_header=None):
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            if cookie_header:
                self.send_header("Set-Cookie", cookie_header)
            self.end_headers()
            self.wfile.write(raw)

        def _make_cookie(self, value, max_age):
            parts = [f"{COOKIE_NAME}={value}", "Path=/", f"Max-Age={max_age}", "HttpOnly", "SameSite=Lax"]
            if secure_cookie:
                parts.append("Secure")
            return "; ".join(parts)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/api/user/health":
                self._send_json(200, {"status": "ok", "service": "atlas-auth"})
                return
            if path == "/api/user/me":
                user = store.get_session_user(self._session_token())
                if not user:
                    self._send_json(200, {"authenticated": False, "email": "", "display_name": "", "watchlist": {}})
                else:
                    self._send_json(200, {
                        "authenticated": True,
                        "email": user["email"],
                        "display_name": user.get("display_name") or "",
                        "watchlist": user["watchlist"],
                    })
                return
            self._send_json(404, {"error": "Not found"})

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            try:
                body = self._read_json()
                if path == "/api/user/send-code":
                    res = store.request_code(body.get("email"), client_ip=self._client_ip())
                    self._send_json(200, res)
                    return
                if path == "/api/user/verify-code":
                    tok, user_data = store.verify_code(body.get("email"), body.get("code"))
                    cookie = self._make_cookie(tok, SESSION_DAYS * 86400)
                    self._send_json(200, user_data, cookie_header=cookie)
                    return
                if path == "/api/user/logout":
                    store.logout(self._session_token())
                    cookie = self._make_cookie("", 0)
                    self._send_json(200, {"ok": True}, cookie_header=cookie)
                    return
                if path == "/api/user/watchlist/merge":
                    user = store.get_session_user(self._session_token())
                    if not user:
                        self._send_json(401, {"error": "未登录"})
                        return
                    wl = store.merge_watchlist(user["user_id"], body.get("items") or [])
                    self._send_json(200, {"ok": True, "watchlist": wl})
                    return
                if path == "/api/user/profile":
                    user = store.get_session_user(self._session_token())
                    if not user:
                        self._send_json(401, {"error": "未登录"})
                        return
                    res = store.update_profile(user["user_id"], body.get("display_name"))
                    self._send_json(200, res)
                    return
                if path == "/api/user/feedback":
                    user = store.get_session_user(self._session_token())
                    email = (user["email"] if user else "") or (body.get("email") or "")
                    res = store.add_feedback(
                        body.get("message"),
                        email=email,
                        page_view=body.get("page_view") or "",
                        client_ip=self._client_ip(),
                    )
                    self._send_json(200, res)
                    return
                self._send_json(404, {"error": "Not found"})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            except Exception as exc:
                self._send_json(500, {"error": str(exc)[:240]})

        def do_PUT(self):
            path = self.path.split("?", 1)[0]
            if path != "/api/user/watchlist":
                self._send_json(404, {"error": "Not found"})
                return
            try:
                user = store.get_session_user(self._session_token())
                if not user:
                    self._send_json(401, {"error": "未登录"})
                    return
                body = self._read_json()
                wl = store.upsert_watch(
                    user["user_id"],
                    body.get("project_id"),
                    bool(body.get("watched")),
                    note=body.get("note", ""),
                )
                self._send_json(200, {"ok": True, "watchlist": wl})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            except Exception as exc:
                self._send_json(500, {"error": str(exc)[:240]})

    return ThreadingHTTPServer((host, port), Handler)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", type=Path, default=DEFAULT_DB)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8531)
    p.add_argument("--insecure-cookie", action="store_true", help="仅用于本地 HTTP 调试")
    args = p.parse_args()
    srv = create_auth_server(args.db, host=args.host, port=args.port, secure_cookie=not args.insecure_cookie)
    print(f"atlas-auth listening on http://{args.host}:{args.port} (db={args.db})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
