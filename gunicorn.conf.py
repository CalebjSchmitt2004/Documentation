"""Gunicorn configuration.

    gunicorn -c gunicorn.conf.py 'app:create_app()'

The app is stateless apart from the filesystem, but writes are serialised by an
in-process lock inside each worker, so keep the worker count modest. Threads
give better behaviour for large uploads and streaming downloads than piling on
processes.
"""

import multiprocessing
import os

bind = f"0.0.0.0:{os.environ.get('DOCS_PORT') or '8080'}"

workers = int(os.environ.get("GUNICORN_WORKERS") or min(4, multiprocessing.cpu_count()))
threads = int(os.environ.get("GUNICORN_THREADS") or 4)
worker_class = "gthread"

timeout = int(os.environ.get("GUNICORN_TIMEOUT") or 300)
graceful_timeout = 30
keepalive = 5

max_requests = 2000
max_requests_jitter = 200

# Uploads can be large; the app enforces DOCS_MAX_UPLOAD_MB itself.
limit_request_line = 8190
limit_request_field_size = 0

accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("GUNICORN_LOGLEVEL", "info")
access_log_format = '%({x-forwarded-for}i)s %(l)s %(u)s %(t)s "%(r)s" %(s)s %(b)s %(D)sµs'

# Trust X-Forwarded-* only when explicitly told to (reverse proxy deployments).
forwarded_allow_ips = os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1")
proxy_allow_ips = forwarded_allow_ips

proc_name = "itglue"
