import os
import sqlite3
import secrets
import re
import time
import hmac
import hashlib
import unicodedata
from typing import Literal
from contextlib import contextmanager
from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/banter")

@contextmanager
def db():
    url = os.getenv("BANTER_DATABASE_URL")
    if url:
        import psycopg
        from psycopg.rows import dict_row
        class Adapter:
            def __init__(self, conn):
                self.conn = conn
            def execute(self, sql, params=()):
                if sql == "BEGIN IMMEDIATE":
                    return self.conn.execute("LOCK TABLE v77_banter_comments IN SHARE ROW EXCLUSIVE MODE")
                sql = sql.replace("comments", "v77_banter_comments").replace("?", "%s")
                return self.conn.execute(sql, params)
        with psycopg.connect(url, connect_timeout=5, row_factory=dict_row) as conn:
            conn.execute("SELECT pg_advisory_xact_lock(770078)")
            conn.execute("CREATE TABLE IF NOT EXISTS v77_banter_comments (id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, body TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', created TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP)")
            conn.execute("CREATE TABLE IF NOT EXISTS v77_banter_events (source TEXT NOT NULL, fingerprint TEXT NOT NULL, stamp BIGINT NOT NULL)")
            conn.execute("CREATE INDEX IF NOT EXISTS v77_banter_events_stamp ON v77_banter_events(stamp)")
            adapter=Adapter(conn)
            moderation_schema(adapter)
            yield adapter
        return
    path = os.getenv("BANTER_DB_PATH")
    if not path:
        raise HTTPException(503, "社群資料庫尚未啟用")
    conn = sqlite3.connect(path, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS comments (id INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', created TEXT DEFAULT CURRENT_TIMESTAMP)")
        conn.execute("CREATE TABLE IF NOT EXISTS v77_banter_events (source TEXT NOT NULL, fingerprint TEXT NOT NULL, stamp INTEGER NOT NULL)")
        conn.execute("CREATE INDEX IF NOT EXISTS v77_banter_events_stamp ON v77_banter_events(stamp)")
        moderation_schema(conn)
        yield conn
        conn.commit()
    finally:
        conn.close()

def moderation_schema(c):
    c.execute("CREATE TABLE IF NOT EXISTS v77_banter_authors (comment_id BIGINT PRIMARY KEY, source TEXT NOT NULL)")
    c.execute("CREATE TABLE IF NOT EXISTS v77_banter_mutes (source TEXT PRIMARY KEY, until_stamp BIGINT NOT NULL)")
    c.execute("CREATE TABLE IF NOT EXISTS v77_banter_reports (comment_id BIGINT NOT NULL, source TEXT NOT NULL, reason TEXT NOT NULL, stamp BIGINT NOT NULL, PRIMARY KEY(comment_id,source))")
    c.execute("CREATE INDEX IF NOT EXISTS v77_banter_reports_stamp ON v77_banter_reports(stamp)")

def rate_secret():
    secret = os.getenv("BANTER_RATE_SECRET")
    if os.getenv("MATCHDAY_CLOUD") == "1":
        if not (secret and os.getenv("BANTER_ADMIN_TOKEN") and os.getenv("BANTER_DATABASE_URL")):
            raise HTTPException(503,"正式社群安全設定尚未完成")
        if secret == os.getenv("BANTER_ADMIN_TOKEN"):
            raise HTTPException(503,"正式社群需獨立限流密鑰")
    return secret or os.getenv("BANTER_ADMIN_TOKEN")

def source_digest(request):
    secret = rate_secret()
    if not secret:
        raise HTTPException(503, "留言安全設定尚未完成")
    host = request.client.host if request and request.client else "local"
    return hmac.new(secret.encode(), ("source:"+host).encode(), hashlib.sha256).hexdigest()

def admin(auth):
    token = os.getenv("BANTER_ADMIN_TOKEN")
    if not token or not secrets.compare_digest((auth or "").encode("utf-8"), ("Bearer " + token).encode("utf-8")):
        raise HTTPException(403, "需要站長權限")

class Comment(BaseModel):
    body: str = Field(min_length=1, max_length=500)

@router.get("/comments")
def public_comments():
    with db() as c:
        return [dict(r) for r in c.execute("SELECT id,body,created FROM comments WHERE state='approved' ORDER BY id DESC LIMIT 100")]

@router.post("/comments", status_code=201)
def submit(req: Comment, request: Request = None):
    if os.getenv("BANTER_SUBMISSIONS_ENABLED") != "1":
        raise HTTPException(503, "留言尚未開放")
    body = req.body.strip()
    if not body:
        raise HTTPException(400, "留言不可空白")
    if re.search(r"https?://|www\.|[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?<!\d)09(?:[\s-]?\d){8}(?!\d)", body, re.I):
        raise HTTPException(400, "請移除連結及聯絡資訊")
    secret = rate_secret()
    if not secret:
        raise HTTPException(503, "留言安全設定尚未完成")
    digest = lambda v: hmac.new(secret.encode(), v.encode(), hashlib.sha256).hexdigest()
    source = source_digest(request)
    normalized = " ".join(unicodedata.normalize("NFKC",body).casefold().split())
    fingerprint = digest("body:"+normalized)
    now = int(time.time())
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("DELETE FROM v77_banter_events WHERE stamp < ?", (now-600,))
        c.execute("DELETE FROM v77_banter_mutes WHERE until_stamp <= ?", (now,))
        if c.execute("SELECT source FROM v77_banter_mutes WHERE source=? AND until_stamp>?", (source,now)).fetchone():
            raise HTTPException(403,"此留言來源暫時禁言")
        if c.execute("SELECT count(*) AS total FROM v77_banter_events WHERE source=? AND stamp>=?", (source,now-60)).fetchone()["total"] >= 5:
            raise HTTPException(429, "留言太頻繁，請稍後再試")
        if c.execute("SELECT count(*) AS total FROM v77_banter_events WHERE stamp>=?", (now-60,)).fetchone()["total"] >= 30:
            raise HTTPException(429, "留言流量過高，請稍後再試")
        if c.execute("SELECT count(*) AS total FROM v77_banter_events WHERE fingerprint=?", (fingerprint,)).fetchone()["total"]:
            raise HTTPException(409, "近期已有相同留言")
        c.execute("INSERT INTO v77_banter_events(source,fingerprint,stamp) VALUES (?,?,?)", (source,fingerprint,now))
        if c.execute("SELECT count(*) AS total FROM comments WHERE state='pending'").fetchone()["total"] >= 100:
            raise HTTPException(429, "待審核佇列已滿")
        row=c.execute("INSERT INTO comments(body) VALUES (?) RETURNING id", (body,)).fetchone()
        c.execute("INSERT INTO v77_banter_authors(comment_id,source) VALUES (?,?)",(row["id"],source))
    return {"state":"pending"}

@router.get("/admin/comments")
def queue(authorization: str | None = Header(None)):
    admin(authorization)
    with db() as c:
        return [dict(r) for r in c.execute("SELECT c.id,c.body,c.state,c.created,(SELECT count(*) FROM v77_banter_reports r WHERE r.comment_id=c.id) AS report_count,(SELECT count(*) FROM v77_banter_authors a WHERE a.comment_id=c.id) AS can_mute,(SELECT max(m.until_stamp) FROM v77_banter_authors a JOIN v77_banter_mutes m ON a.source=m.source WHERE a.comment_id=c.id) AS muted_until FROM comments c ORDER BY report_count DESC,c.id DESC LIMIT 200")]

@router.post("/admin/comments/{comment_id}/approve")
def approve(comment_id: int, authorization: str | None = Header(None)):
    admin(authorization)
    with db() as c:
        if not c.execute("UPDATE comments SET state='approved' WHERE id=? AND state='pending'", (comment_id,)).rowcount:
            raise HTTPException(404, "找不到待審留言")
    return {"ok":True}

@router.delete("/admin/comments/{comment_id}")
def remove(comment_id: int, authorization: str | None = Header(None)):
    admin(authorization)
    with db() as c:
        if not c.execute("DELETE FROM comments WHERE id=?", (comment_id,)).rowcount:
            raise HTTPException(404, "找不到留言")
        c.execute("DELETE FROM v77_banter_reports WHERE comment_id=?", (comment_id,))
        c.execute("DELETE FROM v77_banter_authors WHERE comment_id=?", (comment_id,))
    return {"ok":True}


class Report(BaseModel):
    reason: Literal["attack","privacy","spam","other"]

@router.post("/comments/{comment_id}/report",status_code=201)
def report(comment_id: int, req: Report, request: Request):
    if os.getenv("BANTER_SUBMISSIONS_ENABLED") != "1":
        raise HTTPException(503,"社群尚未開放")
    source=source_digest(request)
    now=int(time.time())
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        if not c.execute("SELECT id FROM comments WHERE id=? AND state='approved'",(comment_id,)).fetchone():
            raise HTTPException(404,"找不到公開留言")
        if c.execute("SELECT count(*) AS total FROM v77_banter_reports WHERE source=? AND stamp>=?",(source,now-60)).fetchone()["total"]>=10:
            raise HTTPException(429,"檢舉太頻繁")
        if c.execute("SELECT count(*) AS total FROM v77_banter_reports WHERE stamp>=?",(now-60,)).fetchone()["total"]>=100:
            raise HTTPException(429,"檢舉流量過高")
        if c.execute("SELECT 1 FROM v77_banter_reports WHERE comment_id=? AND source=?",(comment_id,source)).fetchone():
            raise HTTPException(409,"已檢舉此留言")
        c.execute("INSERT INTO v77_banter_reports(comment_id,source,reason,stamp) VALUES (?,?,?,?)",(comment_id,source,req.reason,now))
    return {"ok":True}

@router.post("/admin/comments/{comment_id}/mute")
def mute(comment_id: int, authorization: str | None = Header(None)):
    admin(authorization)
    until=int(time.time())+86400
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        row=c.execute("SELECT source FROM v77_banter_authors WHERE comment_id=?",(comment_id,)).fetchone()
        if not row:
            raise HTTPException(404,"此留言沒有可用來源資料")
        c.execute("INSERT INTO v77_banter_mutes(source,until_stamp) VALUES (?,?) ON CONFLICT(source) DO UPDATE SET until_stamp=excluded.until_stamp",(row["source"],until))
    return {"ok":True,"until":until}

@router.post("/admin/comments/{comment_id}/unmute")
def unmute(comment_id: int, authorization: str | None = Header(None)):
    admin(authorization)
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        row=c.execute("SELECT source FROM v77_banter_authors WHERE comment_id=?",(comment_id,)).fetchone()
        if not row:
            raise HTTPException(404,"此留言沒有可用來源資料")
        c.execute("DELETE FROM v77_banter_mutes WHERE source=?",(row["source"],))
    return {"ok":True}

@router.get("/admin/comments/{comment_id}/reports")
def report_summary(comment_id: int, authorization: str | None = Header(None)):
    admin(authorization)
    with db() as c:
        return [dict(r) for r in c.execute("SELECT reason,count(*) AS total FROM v77_banter_reports WHERE comment_id=? GROUP BY reason",(comment_id,))]


@router.get("/admin/mutes")
def active_mutes(authorization: str | None = Header(None)):
    admin(authorization)
    now=int(time.time())
    with db() as c:
        return [dict(r) for r in c.execute("SELECT source AS mute_id,until_stamp FROM v77_banter_mutes WHERE until_stamp>? ORDER BY until_stamp DESC LIMIT 200",(now,))]

@router.delete("/admin/mutes/{mute_id}")
def revoke_mute(mute_id: str, authorization: str | None = Header(None)):
    admin(authorization)
    if not re.fullmatch("[0-9a-f]{64}",mute_id):
        raise HTTPException(400,"禁言識別碼錯誤")
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        if not c.execute("DELETE FROM v77_banter_mutes WHERE source=?",(mute_id,)).rowcount:
            raise HTTPException(404,"找不到禁言紀錄")
    return {"ok":True}
