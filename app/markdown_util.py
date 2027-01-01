"""Markdown rendering with a small, safe allow-list."""

from __future__ import annotations

import re

import bleach
import markdown as md_lib

ALLOWED_TAGS = set(bleach.sanitizer.ALLOWED_TAGS) | {
    "p",
    "br",
    "hr",
    "pre",
    "code",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
    "img",
    "del",
    "ins",
    "input",
    "details",
    "summary",
    "sup",
    "sub",
    "kbd",
    "dl",
    "dt",
    "dd",
}
ALLOWED_ATTRS = {
    "*": ["class", "id", "title"],
    "a": ["href", "title", "rel", "target"],
    "img": ["src", "alt", "title", "width", "height"],
    # aria-label is allowed so a rendered task checkbox carries its item's text
    # as its accessible name; the control is decorative and disabled.
    "input": ["type", "checked", "disabled", "aria-label", "title"],
    "th": ["align"],
    "td": ["align"],
    "code": ["class"],
}


TASK_RE = re.compile(r"^(\s*)[-*+] \[([ xX])\] (.*)$")


def _task_lists(text: str) -> str:
    """Turn ``- [ ] item`` / ``- [x] item`` into real checkboxes."""
    out = []
    for line in text.splitlines():
        m = TASK_RE.match(line)
        if m:
            indent, mark, label = m.groups()
            checked = " checked" if mark.lower() == "x" else ""
            # The checkbox is decorative: the state lives in the text and the
            # control is disabled. Give it the item's text as its accessible
            # name so a screen reader says "Mark the DNS record, checkbox,
            # checked" instead of just "checkbox" eight times.
            safe = (
                label.replace("&", "&amp;")
                .replace('"', "&quot;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
            )
            state = "Done" if mark.lower() == "x" else "Not done"
            out.append(
                f'{indent}<input type="checkbox" disabled{checked} '
                f'aria-label="{state}: {safe}" title="{state}"> {label}'
            )
        else:
            out.append(line)
    return "\n".join(out)


def render_markdown(text: str) -> str:
    if not text:
        return ""
    text = _task_lists(text)
    html = md_lib.markdown(
        text,
        extensions=["fenced_code", "tables", "toc", "sane_lists", "nl2br", "attr_list"],
        output_format="html5",
    )
    clean = bleach.clean(
        html,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRS,
        protocols=["http", "https", "mailto", "data"],
        strip=True,
    )
    return clean


def plain_text(text: str, limit: int = 2000) -> str:
    """Markdown -> readable text, useful for previews and index entries."""
    html = render_markdown(text)
    txt = re.sub(r"<[^>]+>", " ", html)
    txt = re.sub(r"&nbsp;?", " ", txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt[:limit]


def excerpt(text: str, term: str = "", limit: int = 240) -> str:
    txt = plain_text(text, 200000)
    if not txt:
        return ""
    if term:
        idx = txt.lower().find(term.lower())
        if idx > 60:
            start = idx - 60
            txt = "…" + txt[start:]
    return txt[:limit] + ("…" if len(txt) > limit else "")
