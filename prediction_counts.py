"""One row per Taipei day, no match or visitor identifiers."""
from datetime import datetime
import logging
import os
from zoneinfo import ZoneInfo

TAIPEI = ZoneInfo("Asia/Taipei")
INCREMENT = """
    INSERT INTO public.v77_prediction_days AS d (day, hits) VALUES (%s, 1)
    ON CONFLICT (day) DO UPDATE SET hits = d.hits + 1
"""
READ = """
    SELECT COALESCE(SUM(hits), 0), COALESCE(MAX(CASE WHEN day = %s THEN hits END), 0)
    FROM public.v77_prediction_days
"""


def counts(increment=False):
    url = os.getenv("V77_COUNTER_URL")
    if not url:
        return None
    try:
        import psycopg
        day = datetime.now(TAIPEI).date()
        with psycopg.connect(url, connect_timeout=4) as con:
            con.execute("SET LOCAL statement_timeout = 3000")
            if increment:
                con.execute(INCREMENT, (day,))
            total, daily = con.execute(READ, (day,)).fetchone()
        return {"total": int(total), "today": int(daily), "date": day.isoformat()}
    except Exception as exc:
        # Counter downtime must not prevent a user from seeing a successful prediction.
        logging.getLogger(__name__).warning("Counter unavailable (%s)", type(exc).__name__)
        return None
