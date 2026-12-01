import os
import time
import hashlib
from contextlib import contextmanager
from typing import Literal
from uuid import UUID
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/goat")
class Batch(BaseModel):
    client: UUID
    batch: UUID
    player: Literal["messi", "ronaldo"]
    count: int = Field(ge=1, le=30, strict=True)

@contextmanager
def database():
    url = os.getenv("BANTER_DATABASE_URL")
    if not url:
        raise HTTPException(503, "全球助力資料庫尚未開放")
    import psycopg
    with psycopg.connect(url, connect_timeout=5) as c:
        c.execute("SELECT pg_advisory_xact_lock(770077)")
        c.execute("CREATE TABLE IF NOT EXISTS v77_goat_totals (player TEXT PRIMARY KEY, total BIGINT NOT NULL DEFAULT 0)")
        c.execute("CREATE TABLE IF NOT EXISTS v77_goat_batches (id UUID PRIMARY KEY, client UUID NOT NULL, player TEXT NOT NULL, count INTEGER NOT NULL, source TEXT NOT NULL, created BIGINT NOT NULL)")
        c.execute("CREATE INDEX IF NOT EXISTS v77_goat_source_time ON v77_goat_batches(source,created)")
        c.execute("CREATE INDEX IF NOT EXISTS v77_goat_client_time ON v77_goat_batches(client,created)")
        yield c

def totals(c):
    result = {"messi":0,"ronaldo":0}
    result.update(dict(c.execute("SELECT player,total FROM v77_goat_totals").fetchall()))
    return result

@router.get("/totals")
def read():
    with database() as c:
        return totals(c)

@router.post("/clicks")
def click(b: Batch, request: Request):
    salt = os.getenv("GOAT_RATE_SECRET")
    if os.getenv("GOAT_CLICKS_ENABLED") != "1" or not salt:
        raise HTTPException(503, "全球助力尚未開放")
    source = hashlib.sha256((salt + ":" + (request.client.host if request.client else "unknown")).encode()).hexdigest()
    now = int(time.time())
    with database() as c:
        old = c.execute("SELECT client,player,count FROM v77_goat_batches WHERE id=%s",(b.batch,)).fetchone()
        if old:
            if old != (b.client,b.player,b.count):
                raise HTTPException(409,"批次識別衝突")
            return {"accepted":b.count,"totals":totals(c)}
        for field,value,cap in (("client",b.client,120),("source",source,600)):
            used = c.execute(f"SELECT COALESCE(SUM(count),0) FROM v77_goat_batches WHERE {field}=%s AND created>%s",(value,now-60)).fetchone()[0]
            if used+b.count>cap:
                raise HTTPException(429,"點擊過快，請稍候")
        c.execute("INSERT INTO v77_goat_batches VALUES (%s,%s,%s,%s,%s,%s)",(b.batch,b.client,b.player,b.count,source,now))
        c.execute("INSERT INTO v77_goat_totals(player,total) VALUES (%s,%s) ON CONFLICT(player) DO UPDATE SET total=v77_goat_totals.total+EXCLUDED.total",(b.player,b.count))
        return {"accepted":b.count,"totals":totals(c)}
