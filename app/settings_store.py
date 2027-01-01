"""Instance settings: branding, access mode and colour palettes.

Everything an admin can change from the Settings panel lives in one file,
``data/settings.json``, so it stays readable and editable by hand or by an
AI agent — the same principle as the rest of the vault.

Precedence, highest first:

1. what the admin saved in Settings            (``data/settings.json``)
2. the environment variable of the same name   (``APP_NAME``, ``DOCS_USER`` …)
3. the built-in defaults in :class:`app.config.Config`

That ordering means a container can pin values with env vars, while a homelab
user can still tweak things in the UI without rebuilding.
"""

from __future__ import annotations

import colorsys
import copy
import re
from pathlib import Path
from typing import Any

from .storage import read_json, write_json
from .utils import iso

SETTINGS_FILE = "settings.json"

# ---------------------------------------------------------------------------
# colour palettes
# ---------------------------------------------------------------------------
# A palette only needs a handful of seeds. Everything else (hover tints, soft
# backgrounds, borders) is derived, so a user can pick four colours and get a
# coherent theme out of it.
PALETTE_FIELDS = [
    ("accent", "Accent", "Buttons, links, active tabs"),
    ("sidebar", "Sidebar", "Global navigation background"),
    ("accent_alt", "Secondary accent", "Create button, brand dot"),
    ("surface", "Surface", "Cards, tables, top bar"),
    ("bg", "Page background", "Behind the cards"),
    ("text", "Text", "Body copy"),
]

# The shipped look. Values are hex without the leading '#'.
DEFAULT_PALETTE_LIGHT = {
    "accent": "1a73c9",
    "sidebar": "0d2235",
    "accent_alt": "f08c1e",
    "surface": "ffffff",
    "bg": "f2f4f7",
    "text": "16232e",
}

DEFAULT_PALETTE_DARK = {
    "accent": "1a73c9",
    "sidebar": "08131e",
    "accent_alt": "f08c1e",
    "surface": "101f2e",
    "bg": "0a1520",
    "text": "e6eef5",
}

# Ready-made starting points shown as swatches in Settings.
#
# In light mode the two *button* seeds (``accent`` for Save/primary, ``accent_alt``
# for the Create button and the brand dot) deliberately reuse the dark-mode
# values. A mid-tone brand colour that reads as a crisp fill on a dark surface is
# too dark to feel like a button on a white one, so light mode takes the brighter
# dark-mode pair and lets everything else (hover tints, borders, soft
# backgrounds) be derived from it.
#
# Text and chrome seeds (``sidebar``, ``surface``, ``bg``, ``text``) stay
# mode-specific — those are what actually make light look like light.
PRESET_PALETTES: list[dict[str, Any]] = [
    {
        "id": "itglue",
        "name": "Navy blue",
        "light": dict(DEFAULT_PALETTE_LIGHT),
        "dark": dict(DEFAULT_PALETTE_DARK),
    },
    {
        "id": "slate",
        "name": "Slate & teal",
        "light": {
            "accent": "2dd4bf",
            "sidebar": "1e293b",
            "accent_alt": "0d9488",
            "surface": "ffffff",
            "bg": "f1f5f9",
            "text": "0f172a",
        },
        "dark": {
            "accent": "2dd4bf",
            "sidebar": "0b1220",
            "accent_alt": "0d9488",
            "surface": "111c2b",
            "bg": "080f19",
            "text": "e2e8f0",
        },
    },
    {
        "id": "plum",
        "name": "Plum & amber",
        "light": {
            "accent": "a78bfa",
            "sidebar": "241c35",
            "accent_alt": "fbbf24",
            "surface": "ffffff",
            "bg": "f5f3ff",
            "text": "1f1b2e",
        },
        "dark": {
            "accent": "a78bfa",
            "sidebar": "140f20",
            "accent_alt": "fbbf24",
            "surface": "1d1729",
            "bg": "0d0a14",
            "text": "ede9fe",
        },
    },
    {
        "id": "forest",
        "name": "Forest & lime",
        "light": {
            "accent": "4ade80",
            "sidebar": "14281c",
            "accent_alt": "a3e635",
            "surface": "ffffff",
            "bg": "f0f6f1",
            "text": "14281c",
        },
        "dark": {
            "accent": "4ade80",
            "sidebar": "0a1610",
            "accent_alt": "a3e635",
            "surface": "0f2118",
            "bg": "070f0a",
            "text": "dcfce7",
        },
    },
    {
        "id": "graphite",
        "name": "Graphite & red",
        "light": {
            "accent": "f87171",
            "sidebar": "18181b",
            "accent_alt": "fb923c",
            "surface": "ffffff",
            "bg": "f4f4f5",
            "text": "18181b",
        },
        "dark": {
            "accent": "f87171",
            "sidebar": "0b0b0d",
            "accent_alt": "fb923c",
            "surface": "141417",
            "bg": "08080a",
            "text": "f4f4f5",
        },
    },
]

HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$|^#?([0-9a-fA-F]{3})$")


def normalise_hex(value: str | None, fallback: str = "000000") -> str:
    """Accept '#abc', 'abc', '#aabbcc' → 'aabbcc' (lowercase, no '#')."""
    if not value:
        return fallback
    match = HEX_RE.match(str(value).strip())
    if not match:
        return fallback
    raw = match.group(1) or match.group(2)
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    return raw.lower()


def _rgb(hex_no_hash: str) -> tuple[int, int, int]:
    h = normalise_hex(hex_no_hash)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _hex(rgb: tuple[float, float, float]) -> str:
    r, g, b = (max(0, min(255, round(c))) for c in rgb)
    return f"{r:02x}{g:02x}{b:02x}"


def mix(a: str, b: str, t: float) -> str:
    """Mix two hex colours; t=0 → a, t=1 → b."""
    rgb_a, rgb_b = _rgb(a), _rgb(b)
    return _hex(tuple(x + (y - x) * t for x, y in zip(rgb_a, rgb_b, strict=True)))


def lighten(hex_no_hash: str, amount: float) -> str:
    return mix(hex_no_hash, "ffffff", amount)


def darken(hex_no_hash: str, amount: float) -> str:
    return mix(hex_no_hash, "000000", amount)


def relative_luminance(hex_no_hash: str) -> float:
    def channel(c: int) -> float:
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = _rgb(hex_no_hash)
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast_ratio(a: str, b: str) -> float:
    la, lb = relative_luminance(a), relative_luminance(b)
    high, low = max(la, lb), min(la, lb)
    return (high + 0.05) / (low + 0.05)


def readable_on(hex_no_hash: str, dark: str | None = None, light: str = "ffffff") -> str:
    """Pick the most legible label colour for a background.

    Chooses by measured contrast among three candidates rather than a luminance
    threshold. Mid-tone brand colours sit either side of any fixed cut-off, and
    a threshold silently picks the *worse* option: white on #a78bfa is 2.7:1
    while dark ink is 5.9:1, and on #0d9488 ink is 4.3:1 while pure black is
    5.6:1. Testing the candidates cannot make either mistake, so button labels
    and badges stay readable for every preset without hand-tuning each one.
    """
    candidates = [light, dark or "16232e", "000000"]
    return max(candidates, key=lambda c: contrast_ratio(hex_no_hash, c))


def is_dark(hex_no_hash: str) -> bool:
    return relative_luminance(hex_no_hash) < 0.4


def rotate_hue(
    hex_no_hash: str, degrees: float, sat_mul: float = 1.0, light_mul: float = 1.0
) -> str:
    r, g, b = _rgb(hex_no_hash)
    hue, light, sat = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
    hue = (hue + degrees / 360.0) % 1.0
    sat = max(0.0, min(1.0, sat * sat_mul))
    light = max(0.04, min(0.96, light * light_mul))
    return _hex(tuple(c * 255 for c in colorsys.hls_to_rgb(hue, light, sat)))




def _harder_surface(a: str, b: str) -> str:
    """The lighter of two backgrounds — the harder one for dark text to clear.

    Secondary text sits on both the page background and card surfaces. Meeting
    contrast on the lighter surface means it also passes on the darker one.
    """
    return a if relative_luminance(a) >= relative_luminance(b) else b


def _ensure_contrast(colour: str, background: str, minimum: float) -> str:
    """Push ``colour`` toward black (or white) until it clears ``minimum``.

    Derived palette shades are computed by mixing, which has no idea whether the
    result is legible. A custom accent or a very light seed can produce grey
    caption text that fails WCAG AA. Rather than hand-tuning each preset, walk
    the colour toward the opposite end of the scale in small steps until it is
    readable on ``background``.

    Only used for secondary text; brand and status colours are left alone.
    """
    def _lum(hex_no_hash: str) -> float:
        return relative_luminance(hex_no_hash)

    def _ratio(a: str, b: str) -> float:
        la, lb = _lum(a), _lum(b)
        high, low = max(la, lb), min(la, lb)
        return (high + 0.05) / (low + 0.05)

    if _ratio(colour, background) >= minimum:
        return colour

    # decide the direction once: go lighter on a dark background, darker on a light one
    target = "ffffff" if _lum(background) < 0.5 else "000000"
    best = colour
    for step in range(1, 21):
        candidate = mix(colour, target, step * 0.05)
        best = candidate
        if _ratio(candidate, background) >= minimum:
            return candidate
    return best


def hover_shade(fill: str, background: str, minimum: float = 1.15) -> str:
    """A hover shade that is actually *visible* against its resting fill.

    A fixed percentage cannot do this: 14% of a pale accent such as #fbbf24 is
    only about 1.07:1, which reads as no feedback at all, while the same step on
    a dark accent is plenty. So step away from the background in small
    increments until the change clears ``minimum``, giving every preset a hover
    state the eye can see. Direction is away from the surface the fill sits on:
    darker on light surfaces, lighter on dark ones.
    """
    on_dark = relative_luminance(background) < 0.35
    target = "ffffff" if on_dark else "000000"
    best = fill
    for step in range(1, 41):
        candidate = mix(fill, target, step * 0.02)
        best = candidate
        if contrast_ratio(candidate, fill) >= minimum:
            return candidate
    return best


def build_palette(seed: dict[str, str], mode: str = "light") -> dict[str, str]:
    """Expand a 6-colour seed into the full set of CSS custom properties."""
    p = {
        k: normalise_hex(seed.get(k), DEFAULT_PALETTE_LIGHT[k])
        for k in ("accent", "sidebar", "accent_alt", "surface", "bg", "text")
    }
    dark = mode == "dark"

    accent = p["accent"]
    sidebar = p["sidebar"]
    surface = p["surface"]
    bg = p["bg"]
    text = p["text"]

    # Derive the neutral ramp from the mode, then tint it very slightly toward
    # the accent so a palette never looks pasted on.
    if dark:
        surface_2 = mix(surface, accent, 0.06)
        surface_3 = mix(surface, accent, 0.11)
        border = mix(surface, "ffffff", 0.14)
        border_2 = mix(surface, "ffffff", 0.08)
        border_strong = mix(surface, "ffffff", 0.22)
        text_2 = mix(text, bg, 0.28)
        # 0.48 washed out to ~3.5:1 on the page background, under WCAG AA for
        # body text. Check against both the page and the card surface, because
        # captions appear on each, and take the harder target.
        text_3 = _ensure_contrast(
            mix(text, bg, 0.36), _harder_surface(bg, surface), 4.8
        )
        row_hover = mix(surface, accent, 0.09)
        row_selected = mix(surface, accent, 0.18)
        topbar = surface
    else:
        surface_2 = mix(surface, accent, 0.025)
        surface_3 = mix(surface, accent, 0.06)
        border = mix(text, surface, 0.86)
        border_2 = mix(text, surface, 0.92)
        border_strong = mix(text, surface, 0.76)
        text_2 = mix(text, surface, 0.30)
        # the dark surface is forgiving; nudge toward the text colour until it
        # clears AA so a pale custom palette cannot produce unreadable captions
        text_3 = _ensure_contrast(
            mix(text, surface, 0.52), _harder_surface(bg, surface), 4.8
        )
        row_hover = mix(surface, accent, 0.04)
        row_selected = mix(surface, accent, 0.10)
        topbar = surface

    accent_soft = mix(accent, surface, 0.88 if not dark else 0.80)
    accent_alt = p["accent_alt"]

    # Hover must be *visible* — see hover_shade. Direction follows the surface
    # the fill sits on, so a pale accent darkens in dark mode (#2dd4bf) while a
    # navy one still brightens (#1a73c9).
    accent_hover = hover_shade(accent, surface)
    accent_alt_hover = hover_shade(accent_alt, surface)

    # A preset may reuse its dark-mode accents in light mode for button fills, and
    # those are bright. Fine as a fill with a dark label, unreadable as *text* on
    # a white card (a light teal sits at ~1.9:1). So light mode derives a separate
    # "on light" shade by walking the accent toward black until it clears AA,
    # and --accent-text picks between them per mode. Dark mode needs the mirror
    # image: a navy accent (#1a73c9) on a near-black surface is only 3.4:1, so it
    # is lifted until it clears the same bar.
    if dark:
        accent_text = _ensure_contrast(accent, surface, 5.0)
        accent_alt_text = _ensure_contrast(accent_alt, surface, 5.0)
    else:
        accent_text = _ensure_contrast(accent, surface, 5.0)
        accent_alt_text = _ensure_contrast(accent_alt, surface, 5.0)

    return {
        # brand
        "--blue-600": accent,
        "--blue-500": lighten(accent, 0.12) if not dark else accent,
        "--blue-100": accent_soft,
        "--navy-900": darken(sidebar, 0.35),
        "--navy-800": darken(sidebar, 0.20),
        "--navy-700": rotate_hue(sidebar, 8, 1.05, 1.25),
        "--navy-600": rotate_hue(sidebar, 8, 1.0, 1.45),
        "--orange-500": accent_alt,
        "--orange-100": mix(accent_alt, surface, 0.88 if not dark else 0.80),
        "--accent-hover": accent_hover,
        "--accent-alt-hover": accent_alt_hover,
        # the accent as *text on a surface* — legible on a light card even when
        # the accent itself is a bright fill colour
        "--accent-text": accent_text,
        "--accent-alt-text": accent_alt_text,
        # surfaces
        "--bg": bg,
        "--surface": surface,
        "--surface-2": surface_2,
        "--surface-3": surface_3,
        "--sidebar-bg": sidebar,
        "--sidebar-bg-2": darken(sidebar, 0.18),
        "--topbar-bg": topbar,
        "--row-hover": row_hover,
        "--row-selected": row_selected,
        # text
        "--text": text,
        "--text-2": text_2,
        "--text-3": text_3,
        "--text-inv": readable_on(accent),
        "--alt-text-inv": readable_on(accent_alt),
        "--sidebar-text": mix(sidebar, "ffffff", 0.62),
        "--sidebar-text-active": "#ffffff",
        # lines
        "--border": border,
        "--border-2": border_2,
        "--border-strong": border_strong,
        # status (kept legible against the chosen surface)
        "--ok": "1e874b" if not dark else "4ade80",
        "--ok-bg": mix("1e874b", surface, 0.86 if not dark else 0.80),
        "--warn": "b26a00" if not dark else "fbbf24",
        "--warn-bg": mix("b26a00", surface, 0.86 if not dark else 0.80),
        "--danger": "c02b2b" if not dark else "f87171",
        "--danger-bg": mix("c02b2b", surface, 0.88 if not dark else 0.80),
        "--info": "1a6fb8" if not dark else "60a5fa",
        "--info-bg": mix("1a6fb8", surface, 0.88 if not dark else 0.80),
        "--muted": text_3,
        "--muted-bg": surface_3,
        "--shadow-sm": f"0 1px 2px {rgba(sidebar, 0.08)}",
        "--shadow": f"0 2px 8px {rgba(sidebar, 0.10)}",
        "--shadow-lg": f"0 12px 32px {rgba(sidebar, 0.20)}",
        # RGB triples so CSS can build rgba() gradients portably
        # (color-mix() with var() is not dependable across browsers).
        "--accent-rgb": ", ".join(str(c) for c in _rgb(accent)),
        "--accent-alt-rgb": ", ".join(str(c) for c in _rgb(p["accent_alt"])),
        "--sidebar-rgb": ", ".join(str(c) for c in _rgb(sidebar)),
        "--surface-rgb": ", ".join(str(c) for c in _rgb(surface)),
        "--bg-rgb": ", ".join(str(c) for c in _rgb(bg)),
    }


def rgba(hex_no_hash: str, alpha: float) -> str:
    r, g, b = _rgb(hex_no_hash)
    return f"rgba({r}, {g}, {b}, {alpha})"


def palette_css(palette: dict[str, dict[str, str]]) -> str:
    """Emit the CSS that overrides app.css for a custom palette."""
    lines = ["/* generated from data/settings.json — do not edit by hand */"]
    light = build_palette(palette.get("light", DEFAULT_PALETTE_LIGHT), "light")
    dark = build_palette(palette.get("dark", DEFAULT_PALETTE_DARK), "dark")

    def fmt(key: str, value: str) -> str:
        if key.endswith("-rgb") or value.startswith(("0 ", "rgba")):
            return f"  {key}: {value};"
        return f"  {key}: #{value.lstrip('#')};"

    lines.append(":root {")
    lines += [fmt(k, v) for k, v in light.items()]
    lines.append("}")
    lines.append('[data-theme="dark"] {')
    lines += [fmt(k, v) for k, v in dark.items()]
    lines.append("}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# defaults
# ---------------------------------------------------------------------------
DEFAULT_SETTINGS: dict[str, Any] = {
    "branding": {
        "app_name": "Documentation",
        "tagline": "Documentation platform",
        "logo_text": "IT",
        "logo_url": "",  # uploaded image, served from /instance/logo
        "logo_icon": "",  # optional separate small icon
        "accent_shape": "rounded",  # rounded | square | circle
    },
    "access": {
        # org_scope controls the shape of the vault itself:
        #   "single" = one organization IS the whole vault; the Organizations
        #              list and client tree disappear and the sidebar shows the
        #              collections directly. (default)
        #   "multi"  = many organizations, client tree in the sidebar.
        # A self-hosted documentation vault is usually one company, so single is
        # the sensible out-of-the-box shape; Settings → Access switches it.
        "org_scope": "single",
        # which organization is the whole vault in single-org mode. Empty means
        # "the first one", so switching modes never requires a choice up front.
        "primary_org_id": "",
        # accounts are independent of org scope: you can run a single-org vault
        # with several logins, or a multi-org vault with just the env admin.
        # Off by default: one shared password is the least setup, and turning
        # this on is a deliberate decision about who can sign in.
        "accounts_enabled": False,
        "allow_self_signup": False,
    },
    # Which optional collections exist at all. Every module ships ENABLED; an
    # empty dict means "all on", and anything absent is treated as on too, so a
    # vault written before a module existed keeps every section. The Settings →
    # Modules panel writes an explicit False for whatever you switch off.
    # Per-organization overrides live on the organization record (app/modules.py).
    "modules": {},
    "appearance": {
        "active_palette": "itglue",  # a preset id, or "custom"
        "palette": {"light": dict(DEFAULT_PALETTE_LIGHT), "dark": dict(DEFAULT_PALETTE_DARK)},
        "default_theme": "light",  # light | dark
        "show_theme_toggle": True,
    },
    "auth": {
        # scrypt hash set from the user menu ("Change password"). When empty the
        # DOCS_PASSWORD environment variable is authoritative.
        "admin_password_hash": "",
        # username for the single-admin login page; empty = DOCS_USER
        "admin_username": "",
    },
    "login": {
        "heading": "Sign in",
        "subtext": "Documentation for your organization.",
        "show_logo": True,
        "background": "gradient",  # gradient | solid | pattern
    },
}


def _deep_merge(base: dict, patch: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (patch or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


class SettingsStore:
    """Reads and writes data/settings.json next to the vault."""

    def __init__(self, data_dir: Path):
        self.root = Path(data_dir)
        self._cache: dict[str, Any] | None = None

    @property
    def path(self) -> Path:
        return self.root / SETTINGS_FILE

    def load(self, force: bool = False) -> dict[str, Any]:
        if self._cache is not None and not force:
            return self._cache
        raw = read_json(self.path, {}) or {}
        settings = _deep_merge(DEFAULT_SETTINGS, raw if isinstance(raw, dict) else {})
        self._cache = settings
        return settings

    def save(self, patch: dict[str, Any]) -> dict[str, Any]:
        current = self.load(force=True)
        merged = _deep_merge(current, patch)
        merged["updated_at"] = iso()
        self._cache = merged
        write_json(self.path, merged)
        return merged

    def reset(self) -> dict[str, Any]:
        self._cache = copy.deepcopy(DEFAULT_SETTINGS)
        write_json(self.path, self._cache)
        return self._cache

    # -- convenience accessors -------------------------------------------
    def branding(self) -> dict[str, Any]:
        return self.load()["branding"]

    def access(self) -> dict[str, Any]:
        return self.load()["access"]

    def modules(self) -> dict[str, Any]:
        """Global on/off for optional collections. Empty means "all on"."""
        value = self.load().get("modules")
        return value if isinstance(value, dict) else {}

    def appearance(self) -> dict[str, Any]:
        return self.load()["appearance"]

    def login(self) -> dict[str, Any]:
        return self.load()["login"]

    def auth(self) -> dict[str, Any]:
        return self.load()["auth"]

    def org_scope(self) -> str:
        scope = self.access().get("org_scope", "multi")
        return scope if scope in ("single", "multi") else "multi"

    def is_single_org(self) -> bool:
        return self.org_scope() == "single"

    def is_multi_org(self) -> bool:
        return not self.is_single_org()

    def primary_org_id(self) -> str:
        return self.access().get("primary_org_id") or ""

    def accounts_enabled(self) -> bool:
        return bool(self.access().get("accounts_enabled"))

    def is_multi_tenant(self) -> bool:
        """Back-compat: multi-user accounts are available."""
        return self.accounts_enabled()

    def active_palette(self) -> dict[str, dict[str, str]]:
        appearance = self.appearance()
        if appearance.get("active_palette") == "custom":
            return appearance.get("palette", {})
        for preset in PRESET_PALETTES:
            if preset["id"] == appearance.get("active_palette"):
                return {"light": preset["light"], "dark": preset["dark"]}
        return {"light": dict(DEFAULT_PALETTE_LIGHT), "dark": dict(DEFAULT_PALETTE_DARK)}

    def logo_path(self) -> Path | None:
        for candidate in (self.root / "instance" / "logo",):
            if candidate.exists():
                return candidate
        # extension may vary
        folder = self.root / "instance"
        if folder.exists():
            for p in folder.glob("logo.*"):
                return p
        return None
