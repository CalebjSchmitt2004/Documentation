"""Jinja filters."""

from __future__ import annotations

import json

from .markdown_util import render_markdown
from .utils import days_until, human_date, human_size, initials, relative_time, trim


def register_filters(app):
    app.jinja_env.filters["markdown"] = render_markdown
    app.jinja_env.filters["date"] = human_date
    app.jinja_env.filters["datetime"] = lambda v: human_date(v, with_time=True)
    app.jinja_env.filters["ago"] = relative_time
    app.jinja_env.filters["size"] = human_size
    app.jinja_env.filters["initials"] = initials
    app.jinja_env.filters["trim"] = trim
    app.jinja_env.filters["tojson_pretty"] = lambda v: json.dumps(v, indent=2, ensure_ascii=False)
    app.jinja_env.filters["days"] = days_until

    @app.template_filter("masked")
    def masked(value: str, keep: int = 2) -> str:
        if not value:
            return ""
        return "•" * min(len(value), 16)

    @app.template_filter("expiry_tone")
    def expiry_tone(value) -> str:
        d = days_until(value)
        if d is None:
            return "muted"
        if d < 0:
            return "danger"
        if d <= 30:
            return "warn"
        if d <= 90:
            return "info"
        return "ok"
