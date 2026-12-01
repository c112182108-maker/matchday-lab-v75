import os
import sqlite3
import secrets
import re
import time
import hmac
import hashlib
import unicodedata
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
            yield Adapter(conn)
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
        yield conn
        conn.commit()
    finally:
        conn.close()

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
    secret = os.getenv("BANTER_RATE_SECRET") or os.getenv("BANTER_ADMIN_TOKEN")
    if not secret:
        raise HTTPException(503, "留言安全設定尚未完成")
    host = request.client.host if request and request.client else "local"
    digest = lambda v: hmac.new(secret.encode(), v.encode(), hashlib.sha256).hexdigest()
    source = digest("source:"+host)
    normalized = " ".join(unicodedata.normalize("NFKC",body).casefold().split())
    fingerprint = digest("body:"+normalized)
    now = int(time.time())
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("DELETE FROM v77_banter_events WHERE stamp < ?", (now-600,))
        if c.execute("SELECT count(*) AS total FROM v77_banter_events WHERE source=? AND stamp>=?", (source,now-60)).fetchone()["total"] >= 5:
            raise HTTPException(429, "留言太頻繁，請稍後再試")
        if c.execute("SELECT count(*) AS total FROM v77_banter_events WHERE stamp>=?", (now-60,)).fetchone()["total"] >= 30:
            raise HTTPException(429, "留言流量過高，請稍後再試")
        if c.execute("SELECT count(*) AS total FROM v77_banter_events WHERE fingerprint=?", (fingerprint,)).fetchone()["total"]:
            raise HTTPException(409, "近期已有相同留言")
        c.execute("INSERT INTO v77_banter_events(source,fingerprint,stamp) VALUES (?,?,?)", (source,fingerprint,now))
        if c.execute("SELECT count(*) AS total FROM comments WHERE state='pending'").fetchone()["total"] >= 100:
            raise HTTPException(429, "待審核佇列已滿")
        c.execute("INSERT INTO comments(body) VALUES (?)", (body,))
    return {"state":"pending"}

@router.get("/admin/comments")
def queue(authorization: str | None = Header(None)):
    admin(authorization)
    with db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM comments ORDER BY id DESC LIMIT 200")]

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
    return {"ok":True}
