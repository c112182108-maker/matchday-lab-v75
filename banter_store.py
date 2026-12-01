import os
import sqlite3
import secrets
from contextlib import contextmanager
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/banter")

@contextmanager
def db():
    path = os.getenv("BANTER_DB_PATH")
    if not path:
        raise HTTPException(503, "社群資料庫尚未啟用")
    conn = sqlite3.connect(path, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS comments (id INTEGER PRIMARY KEY, body TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', created TEXT DEFAULT CURRENT_TIMESTAMP)")
        yield conn
        conn.commit()
    finally:
        conn.close()

def admin(auth):
    token = os.getenv("BANTER_ADMIN_TOKEN")
    if not token or not secrets.compare_digest(auth or "", "Bearer " + token):
        raise HTTPException(403, "需要站長權限")

class Comment(BaseModel):
    body: str = Field(min_length=1, max_length=500)

@router.get("/comments")
def public_comments():
    with db() as c:
        return [dict(r) for r in c.execute("SELECT id,body,created FROM comments WHERE state='approved' ORDER BY id DESC LIMIT 100")]

@router.post("/comments", status_code=201)
def submit(req: Comment):
    if os.getenv("BANTER_SUBMISSIONS_ENABLED") != "1":
        raise HTTPException(503, "留言尚未開放")
    body = req.body.strip()
    if not body:
        raise HTTPException(400, "留言不可空白")
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        if c.execute("SELECT count(*) FROM comments WHERE state='pending'").fetchone()[0] >= 100:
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
