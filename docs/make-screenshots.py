#!/usr/bin/env python3
"""Regenerate docs/screenshots from a running, seeded instance.

The screenshots are documentation, so they have to match the code that shipped.
Rather than hand-cropping them, this script drives a real browser and fails loudly
if a screen 404s or throws — a broken page should never become a screenshot.

Usage::

    # 1. build a demo vault
    python seed.py --data /tmp/demo --reset

    # 2. serve it
    DOCS_DATA_DIR=/tmp/demo python run.py          # or whatever port you like

    # 3. capture
    python docs/make-screenshots.py --port 8080

Requires Playwright and a Chromium binary::

    python3 -m venv /tmp/pw && /tmp/pw/bin/pip install playwright
    /tmp/pw/bin/python docs/make-screenshots.py --port 8080

Every screen is captured twice: light and dark. Dark is not a separate render —
the app switches theme with a `data-theme` attribute, so the script sets it and
waits for the repaint.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sys.exit(
        "Playwright is required.\n"
        "  python3 -m venv /tmp/pw && /tmp/pw/bin/pip install playwright"
    )

CHROMIUM_CANDIDATES = ("/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome")
OUT_DIR = Path(__file__).resolve().parent / "screenshots"
VIEWPORT = {"width": 1500, "height": 1000}


def find_chromium(explicit: str | None) -> str:
    if explicit:
        return explicit
    for candidate in CHROMIUM_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    sys.exit("No Chromium binary found. Pass --chromium /path/to/chromium")


def api(base: str, path: str, auth: str) -> dict:
    request = urllib.request.Request(base + path)
    request.add_header("Authorization", auth)
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def pick_ids(base: str, auth: str) -> dict:
    """Real ids from the live vault, so every URL is a real record."""
    orgs = api(base, "/api/v1/organizations", auth)["data"]
    if not orgs:
        sys.exit("No organizations in this vault — run seed.py --reset first.")
    org = orgs[0]["id"]
    ids = {"org": org}

    def first(slug: str, match_org: bool = True) -> str:
        try:
            rows = api(base, f"/api/v1/{slug}", auth)["data"]
        except (urllib.error.URLError, ValueError):
            return ""
        for row in rows:
            if not match_org or row.get("organization_id") in (None, org):
                return row["id"]
        return rows[0]["id"] if rows else ""

    ids["config"] = first("configurations")
    ids["document"] = first("documents")
    ids["checklist"] = first("checklists")
    ids["rack"] = first("racks")

    try:
        ipam = api(base, "/api/v1/ipam", auth)["data"]
        ids["subnet"] = next(
            (s["id"] for entry in ipam for s in entry.get("subnets", [])), ""
        )
    except (urllib.error.URLError, ValueError, KeyError):
        ids["subnet"] = ""

    return ids


def main() -> int:
    parser = argparse.ArgumentParser(description="Capture docs screenshots")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--user", default="admin")
    parser.add_argument("--password", default="changeme")
    parser.add_argument("--chromium", default=None)
    parser.add_argument("--only", default="", help="capture just these names, comma separated")
    parser.add_argument("--scale", type=int, default=1)
    args = parser.parse_args()

    base = f"http://{args.host}:{args.port}"
    auth = "Basic " + base64.b64encode(f"{args.user}:{args.password}".encode()).decode()
    ids = pick_ids(base, auth)
    chromium = find_chromium(args.chromium)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # (filename, path, extra, tab)
    #   extra: "back" = switch the rack to its back face
    #   tab:   a settings panel id, or "palette" to open the search overlay
    screens: list[tuple[str, str, str, str]] = [
        ("login", "/login", "", ""),
        ("dashboard", "/", "", ""),
        ("organizations", "/organizations", "", ""),
        ("org", "/o/{org}", "", ""),
        ("configs", "/o/{org}/configurations", "", ""),
        ("config", "/o/{org}/configurations/{config}", "", ""),
        ("documents", "/o/{org}/documents", "", ""),
        ("document", "/o/{org}/documents/{document}", "", ""),
        ("ipam", "/ipam", "", ""),
        ("ipam-subnet", "/o/{org}/ipam/{subnet}", "", ""),
        ("vault", "/passwords", "", ""),
        ("rack", "/o/{org}/racks/{rack}/view", "", ""),
        ("rack-back", "/o/{org}/racks/{rack}/view", "back", ""),
        ("checklist", "/o/{org}/checklists/{checklist}", "", ""),
        ("search", "/", "", "palette"),
        ("settings-branding", "/settings", "", "panel-branding"),
        ("settings-appearance", "/settings", "", "panel-appearance"),
        ("settings-modules", "/settings", "", "panel-modules"),
        ("settings-access", "/settings", "", "panel-access"),
        ("settings-networks", "/settings", "", "panel-networks"),
        ("settings-storage", "/settings", "", "panel-storage"),
    ]

    wanted = {n.strip() for n in args.only.split(",") if n.strip()}
    if wanted:
        screens = [s for s in screens if s[0] in wanted]

    failures: list[str] = []
    written: list[Path] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium, args=["--no-sandbox"])

        # sign in once; the session cookie is reused for every capture
        context = browser.new_context(viewport=VIEWPORT, device_scale_factor=args.scale)
        page = context.new_page()
        page.goto(f"{base}/login", wait_until="load")
        page.fill('input[type="password"]', args.password)
        page.click('button[type="submit"]')
        page.wait_for_load_state("networkidle")

        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        for name, template, extra, tab in screens:
            try:
                path = template.format(**ids)
            except KeyError as exc:
                failures.append(f"{name}: missing id {exc}")
                continue

            if any(placeholder in path for placeholder in ("//", "/None")):
                failures.append(f"{name}: could not build a URL from {template}")
                continue

            for theme in ("light", "dark"):
                errors.clear()
                # the login page is public, so it is fetched before the session exists
                response = page.goto(base + path, wait_until="load", timeout=30000)
                if response is None or response.status >= 400:
                    status = response.status if response else "no response"
                    failures.append(f"{name} [{theme}]: HTTP {status} on {path}")
                    break

                page.evaluate(
                    "theme => { document.documentElement.dataset.theme = theme; }", theme
                )
                page.wait_for_timeout(280)

                # `tab` carries two kinds of affordance: a settings tab, or the
                # "palette" marker meaning "open the search overlay".
                if tab == "palette":
                    if page.locator("#search-trigger").count():
                        page.click("#search-trigger")
                        page.wait_for_timeout(500)
                    else:
                        failures.append(f"{name}: search trigger not found")
                        break
                elif tab:
                    selector = f'[data-panel="{tab}"]'
                    if page.locator(selector).count():
                        page.click(selector)
                        page.wait_for_timeout(320)
                    else:
                        failures.append(f"{name}: tab {tab} not found")
                        break

                if extra == "back":
                    if page.locator('[data-face="back"]').count():
                        page.click('[data-face="back"]')
                        page.wait_for_timeout(500)
                    else:
                        failures.append(f"{name}: rack face control not found")
                        break

                if errors:
                    failures.append(f"{name} [{theme}]: JS error {errors[:2]}")
                    break

                suffix = "" if theme == "light" else "-dark"
                target = OUT_DIR / f"{name}{suffix}.png"
                page.screenshot(path=str(target))
                if target.stat().st_size < 3000:
                    failures.append(
                        f"{name} [{theme}]: screenshot looks blank ({target.stat().st_size} B)"
                    )
                written.append(target)

        browser.close()

    # Anything left over from an older layout is stale documentation — but only
    # on a FULL run. A partial run (--only) must not delete the screenshots it
    # was never asked to produce.
    removed = []
    if not wanted:
        keep = {p.name for p in written}
        for existing in OUT_DIR.glob("*.png"):
            if existing.name not in keep:
                existing.unlink()
                removed.append(existing.name)

    print(f"Captured {len(written)} screenshots into {OUT_DIR}")
    if written:
        sizes = sorted(p.stat().st_size for p in written)
        print(f"  size range: {sizes[0] / 1024:.0f} KB – {sizes[-1] / 1024:.0f} KB")
    if removed:
        print(f"Removed {len(removed)} stale: {', '.join(sorted(removed))}")

    if failures:
        print(f"\nFAILED ({len(failures)}):", file=sys.stderr)
        for failure in failures:
            print(f"  {failure}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
