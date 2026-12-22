# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 librsvg2-bin \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 matchday \
    && chown matchday /app
COPY requirements.txt ./
RUN --mount=type=secret,id=proxy_ca,mode=0444 \
    if [ -s /run/secrets/proxy_ca ]; then export PIP_CERT=/run/secrets/proxy_ca; fi; \
    pip install --no-cache-dir -r requirements.txt

COPY --chown=matchday:matchday . .
USER matchday
ARG MATCHDAY_AS_OF
RUN --mount=type=secret,id=proxy_ca,mode=0444 \
    if [ -s /run/secrets/proxy_ca ]; then export SSL_CERT_FILE=/run/secrets/proxy_ca; fi; \
    python research.py all --years 8 --as-of "${MATCHDAY_AS_OF:-$(TZ=Asia/Taipei date +%F)}" \
    && (python season_replay.py || echo "Replay refresh skipped; retain published Neon snapshot") \
    && python verify_crests.py \
    && python tests/smoke.py

EXPOSE 10000
CMD ["sh", "-c", "exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-10000} --limit-concurrency 16 --no-access-log"]
