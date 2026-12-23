## Visual design spec (implementation notes)

Status: **draft / verified-by-screenshot where possible.** Nothing here is copied
artwork; it is a behavioural description of a dense, navy-chromed MSP
documentation tool, plus the CSS tokens this project actually ships.

---

### 1. Palette

Sampled from published IT Glue marketing pages and product screenshots
(`docs/research/screens/`), then tuned for contrast:

| Token | Light | Dark | Use |
| --- | --- | --- | --- |
| `--navy-900` | `#0b1f33` | – | Page chrome, deepest shadow |
| `--sidebar-bg` | `#0d2235` | `#08131e` | Global left navigation |
| `--navy-700` | `#17375e` | – | Gradients, avatar plates |
| `--blue-600` | `#1a73c9` | same | Primary button, active tab underline, links |
| `--blue-500` | `#2b8ae0` | same | Hover, focus ring, sidebar active bar |
| `--orange-500` | `#f08c1e` | same | Accent: "Create", brand dot, warning-adjacent highlights |
| `--bg` | `#f2f4f7` | `#0a1520` | App background behind cards |
| `--surface` | `#ffffff` | `#101f2e` | Cards, tables, forms |
| `--border` | `#d9e0e7` | `#22374c` | 1px hairlines everywhere |
| `--text` | `#16232e` | `#e6eef5` | Body copy |
| `--text-3` | `#74848f` | `#7b90a3` | Column headers, metadata keys |

Status colours are muted-background pills: `--ok` `#1e874b`, `--warn` `#b26a00`,
`--danger` `#c02b2b`, `--info` `#1a6fb8`. Each has a `*-bg` tint at ~10% opacity.

**Rule of thumb:** chrome is dark navy; content is white cards on light grey.
Never colour a whole table row — use a status pill in its own column.

### 2. Density and type

* Base font `13.5px` (`--fs`), small `12.5`, micro `11.5`. Body font is the
  system UI stack; **monospace is reserved for identifiers, IPs, serials, sizes
  and revision stamps** — that contrast is a big part of the intended feel.
* Table rows are `38px` (`--row-h`), cell padding `0 12px`, uppercase 11.5px
  column headers on `--surface-2`.
* Radii are small and consistent: `4px` controls, `6px` cards, `999px` pills.
* Shadows are minimal: `0 1px 2px rgba(16,42,67,.08)` on cards, a single larger
  shadow on modals and toasts only.

### 3. Page anatomy

```
┌───────────────────────────────────────────────────────────────┐
│ sidebar 232px │ topbar 52px: ☰ | search trigger (flex, max 560) │
│  brand h=52   │                      + Create | theme | avatar  │
│  ─────────    ├───────────────────────────────────────────────┤
│  Dashboard    │ breadcrumb   Organizations / Acme / Configs    │
│  Organizations│ page title + subtitle        [actions right]   │
│  Search       │ tabs ──────────────────────────────────────    │
│  GLOBAL       │ ┌───────────────────────────┬───────────────┐ │
│   Configurations │ table card              │ facet rail /  │ │
│   Passwords   │ │ toolbar: search, filter  │ side panels   │ │
│   …           │ │ thead (uppercase 11.5)   │               │ │
│  ORGANIZATIONS│ │ rows 38px, hover #f5f8fc │               │ │
│   Acme ▸      │ │ pagination               │               │ │
│  SYSTEM       │ └───────────────────────────┴───────────────┘ │
└───────────────────────────────────────────────────────────────┘
```

* The sidebar collapses to a `60px` icon rail (persisted in `localStorage`) and
  slides off-canvas below `860px`.
* The top search is a **trigger**, not an input: clicking (or pressing `/` or
  `⌘K`) opens a centred command palette with grouped results and keyboard
  navigation.
* Page header always: breadcrumb, `h1` 20px, one line of context (counts,
  location, timestamps), then right-aligned actions with the primary action
  last.

### 4. Organisation page tabs

Order shipped: Overview, Configurations, Contacts, Locations, Passwords,
Domains, SSL Certificates, Flexible Assets, Documents, Files, Networks, Vendors,
Websites, Checklists, Expirations, Activity — each with a count badge.
Overview is a two-column layout: About card + Inventory table + recent documents
on the left, Expirations + Activity feed + Vault stats on the right.

### 5. Component behaviour worth copying

1. **Record detail header**: square gradient avatar with the type icon, title,
   then one metadata line — `CFG_…` in mono, `v3`, "updated 2 hours ago by
   admin", tag chips. Actions right: Download, Edit, Delete.
2. **Two-column detail body**: left = the record's own fields in a definition
   grid (`132px` label column, hairline rows, no borders around the grid);
   right = Record metadata, Related items, Revision history, Tags.
3. **Passwords**: the value is a `.secret` monospace box with reveal, copy and
   generate affordances; TOTP codes are large, letter-spaced, grouped `123 456`
   and refresh every 5s from `/api/otp`.
4. **Documents**: rendered Markdown in a `.doc-body` (860px measure) with
   real tables, task lists and blockquotes; the editor gets a formatting toolbar
   and a client-side Preview toggle backed by `POST /api/markdown`.
5. **Files**: dropzone with dashed border that turns blue on drag, per-extension
   colour chips (`PDF` red, `XLS` green, `EXE` dark, `MD` blue), exact byte
   download.
6. **Empty states**: 34px faded icon, short heading, one explanatory sentence,
   and the primary action — never a blank table.
7. **Toasts** bottom-right, 3px coloured left border by kind, auto-dismiss 4–5s.
8. **Facet rail** on list pages: "All / value … count" links, active one tinted
   `--blue-100`.
9. **Dirty-form guard**: `beforeunload` warning whenever a form has unsaved
   edits.
10. **Destructive actions** are `--danger` buttons and always `confirm()` text.

### 6. Things deliberately *not* done

* No rounded "card-inside-card" stacking, no drop shadows on table rows.
* No custom webfont — system stack keeps it fast and familiar.
* No icon-only navigation labels; every item keeps its text label.
* Colour is never the only signal: expiries get both a tone class and a
  "expires in Nd / expired" badge.
