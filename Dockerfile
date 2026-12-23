# syntax=docker/dockerfile:1
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DOCS_DATA_DIR=/data

WORKDIR /app

# Build deps for anything needing a C toolchain, removed again below.
# (qrcode[pil] and Markdown ship wheels, but do not rely on it.)
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential \
 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
 && pip install --no-cache-dir "gunicorn>=21,<24"

COPY . .

# Non-root runtime user; /data must be writable by uid 1000.
RUN apt-get purge -y --auto-remove build-essential \
 && useradd --uid 1000 --create-home --shell /usr/sbin/nologin itglue \
 && mkdir -p /data \
 && chown -R itglue:itglue /data /app

USER itglue
EXPOSE 8080

# python:3.12-slim has no curl, so probe with the stdlib instead.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request,sys; \
sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=4).status==200 else 1)"

CMD ["gunicorn", "-c", "gunicorn.conf.py", "app:create_app()"]
