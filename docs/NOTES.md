# Notes for whoever works on this next

Short, opinionated, and about the things that will bite you. Read this before
changing the rack, network or linking code.

## The invariants

**The rack is authoritative; the configuration carries a copy.** A rack layout is
the physical truth. A configuration stores `rack_id`, `rack_unit`, `rack_cables`,
`vlan_ids` and a couple of guest fields, but those are *derived* — `app/rack_links.py`
computes them from the rack files and writes them, and nothing else may set them by
hand. If you add a field, add it to `STAMP_FIELDS` and to `_patch_for`, and the
existing callers pick it up.

**Links are resolved from both ends at read time, never mirrored.** A record stores
only its own `related_ids`. The other side finds the link by scanning for its own
ref. This means a link cannot rot on one side, but it also means there is no
"unlink from the other record" code path to write — deleting one side of the pair
is enough. `app/linking.py` is the only implementation; do not add a second.

**A disabled module hides, it never deletes.** `app/modules.py` decides what is on;
the routes 404 and the sidebar filters. The records stay on disk untouched. Any new
feature that "cleans up" when a module is switched off is a bug.

**A subnet and a network are the same fact.** `app/netsync.py` keeps them in step
and **adopts** an existing network with a matching CIDR rather than creating a twin.
Duplicates here are the worst possible failure: two records that disagree about the
same VLAN. `_norm()` treats `77`, `"77"` and `77.0` as equal for exactly this reason.

**The palette derives its own colours.** `settings_store.build_palette` mixes
`--text-3` and then walks it toward black/white until it clears WCAG AA on the
*harder* of the page and card surfaces. Do not hard-code a grey in a template; a
hand-picked colour will fail on one of the five presets or in dark mode.

## Things that are load-bearing and look incidental

- `storage.SIDECAR_SUFFIXES` — `<id>.devices.json`, `<id>.links.json`,
  `<id>.hosts.json`. `list_records()` skips these. Forget it and a rack's devices
  appear as phantom racks.
- `racks._assert_free(full_depth=…)` — the full-depth argument describes the device
  *being placed*. Checking only the existing device made the rule asymmetric, so a
  full-depth server could be dropped through a back-mounted PDU.
- `views._form_value` returns an **int** for whole numbers. Returning floats meant
  VLANs were stored as `77.0` and every comparison looked like a change, burning a
  revision on every save.
- `run.py` owns `APP_VERSION`; `app/config.py` parses it rather than duplicating it.
  If you add a second copy, the sign-in page and `/healthz` will eventually
  disagree with the code.

## Testing, and what each layer is for

| Layer | Command | Finds |
|---|---|---|
| Behaviour | `pytest tests/test_sync_and_racks.py tests/test_rack_links.py` | sync invariants, rack placement rules, stamping |
| Smoke | `pytest tests/test_app_smoke.py` | a route that 500s, a template that will not compile, broken JS/CSS |
| Browser | `tools/browser_sweep.py` | contrast, unnamed controls, overflow, JS errors — anything that only exists once rendered |

The browser layer is not optional. It found a `--text-3` contrast failure at 3.5:1
that was live on **every page** and passed every request-level test, because
contrast is a property of the rendered pixel, not of the response body.

`docs/make-screenshots.py` fails loudly on a 404 or a JS error so a broken page can
never become documentation.

## Adding a collection

1. `schemas.COLLECTION_META` + a `fields_for` branch.
2. `storage.ORG_COLLECTIONS` + `COLLECTION_PREFIX`.
3. `modules.OPTIONAL_MODULES` if it should be switchable.
4. `linking.LINKABLE` if records of it can be linked.
5. `api.API_COLLECTIONS` for the JSON:API mirror.
6. Tests: add it to the collection lists in `tests/test_app_smoke.py` and the
   browser sweep's `SCREENS`.

Miss step 2 and it silently saves nowhere; miss step 6 and nothing notices.
