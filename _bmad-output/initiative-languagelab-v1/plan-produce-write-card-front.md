---
title: 'Choose per language whether Vocabulary Produce and Write fronts show the translation or the target-language explanation'
type: 'feature'
ticket: ''
created: '2026-12-09'
status: 'built'
baseline_revision: '5c93a1abf1d7597cc542c96a94e8d51a267d8e22'
route: 'full'
route_source: 'auto'
risk: 'medium'
review: 'quick'
review_source: 'pinned'
lenses_ran: ['quick']
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** Vocabulary Produce and Write cards always prompt with the native-language meaning (`{{Russian}}`) and put the target-language explanation (`{{Hint}}`) under it. The learner wants to choose, separately for English and French, whether the front prompts with the translation or with the explanation alone, to practise recall monolingually.

**Approach:** Two Setup → Configuration settings, `CARD_FRONT_EN` and `CARD_FRONT_FR` (`translation` | `explanation`, default `translation`). The Anki manifest builds each language's Vocabulary Produce/Write front template from its setting; a save applies live and Setup's existing preview/apply writes the template change to Anki.

## Boundaries & Constraints

**Always:** Decisions: Vocabulary only; the explanation is the existing `Hint` field (every item already has one); back templates stay exactly as they are (Produce's back shows `{{FrontSide}}`, so it mirrors whichever front). In `explanation` mode the front prompts with `{{Hint}}` and no Russian; when a note's Hint is empty it falls back to `{{Russian}}`. Default `translation` renders templates byte-identical to today: an existing install sees no Setup drift. Blank means default. Process env still overrides the file. A save needs no restart; Setup then lists Repair templates for the changed language's Vocabulary note type, applied only by a confirmed Setup apply.

**Never:** No new Anki field, no SchemaVersion bump, no migration. No change to Sentence, Understand, Pronounce, Example, Capture or reading-rule templates, nor to any back template or CSS. No LLM prompt change. No Anki write outside a confirmed Setup apply.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Default | Neither key in `.env` | Templates byte-identical to baseline; no template repair in Setup | — |
| Switch EN | Save `CARD_FRONT_EN=explanation` | `restartRequired: false`; Setup plan re-read shows Repair templates for `<Prefix> English Vocabulary` only; after Apply its Produce/Write fronts show Hint, not Russian | Until Apply, feature writes get `setup_required` (existing gate behaviour) |
| Switch back | Save `translation` again | Setup shows the repair back to the original template | — |
| Empty Hint | Explanation mode, note with blank Hint | Front shows the Russian meaning | — |
| Invalid | PUT `CARD_FRONT_FR=foo` | 422, nothing written | Per-field error on `CARD_FRONT_FR` |

</frozen-after-approval>

## Code Map

- `src/language_lab/adapters/anki/templates/vocabulary-{produce,write}-front.html` -- the `translation` variant, unchanged. Add `vocabulary-{produce,write}-front-explanation.html`: same markup with the prompt as `{{#Hint}}<div class="prompt">{{Hint}}</div>{{/Hint}}{{^Hint}}<div class="prompt">{{Russian}}</div>{{/Hint}}` and no separate hint line (Write keeps `{{type:Target}}`). Package data: check `pyproject.toml` includes `templates/*.html` by glob.
- `src/language_lab/adapters/anki/manifest.py:198` `_item_templates(category)` / `:234` `build_manifest(prefix)` -- add keyword `card_fronts: Mapping[Language, CardFront] | None = None` (None → all translation); for Vocabulary, ords 1 and 2 front read the `-explanation` file when that language is `explanation`. Update module docstring.
- `src/language_lab/adapters/anki/migrations.py:46` -- calls `build_manifest(prefix)` only for names; leave it.
- `src/language_lab/domain/catalog.py` -- `CardFront` StrEnum (`translation`, `explanation`) and default.
- `src/language_lab/settings.py` -- `card_front_en`, `card_front_fr: CardFront` (aliases `CARD_FRONT_EN`/`CARD_FRONT_FR`), blank → default (reuse the blank-is-default validator pattern), invalid → 422 per field; add both to `EDITABLE_KEYS` right after `NATIVE_LANGUAGE`; not in `RESTART_KEYS`. A `card_fronts` property → `{Language.EN: …, Language.FR: …}`.
- `src/language_lab/env.example` -- commented `CARD_FRONT_EN=translation` / `CARD_FRONT_FR=translation` with a one-line explanation (`render_config` requires every editable key in the template).
- `src/language_lab/adapters/anki/setup_gate.py:307` `SetupGate` -- `reconfigure(manifest)`: swap `_manifest`, set `state = None`.
- `src/language_lab/adapters/anki/store.py:399` `AnkiConnectStore` -- `reconfigure(manifest)`: swap `_manifest`. Not on the `AnkiStore` port (only the app's own store is reconfigured).
- `src/language_lab/app.py:447` -- build the manifest with `settings.card_fronts`; keep `gate`/store refs; in `apply_settings` (:538), when `anki_client` is not None and `new.card_fronts != applied.card_fronts`, rebuild the manifest, reconfigure gate and store, then `setup.start_refresh()`. Prefix stays the started one.
- `src/language_lab/features/config/service.py` -- `Suggestions.cardFronts: [{id, label}]` ("Translation in your language", "Explanation in the card's language").
- `src/language_lab/static/screens/config-form.js:53` -- "Language" group gains `["CARD_FRONT_EN", "English Produce & Write cards show", "cardFront"]` and the FR twin: a `<select>` from `suggestions.cardFronts`, blank shows the default label.
- `src/language_lab/static/screens/setup.js:694` -- `onSaved` also re-reads the plan (`reread(null)`), so Repair items appear right after a save.
- Docs: `docs/configuration.md` (keys), `docs/anki.md` (what the fronts show), `docs/setup.md` (save then apply).
- Tests: `tests/unit/test_anki_manifest.py` (default identical to files; explanation variant per language; Sentence untouched), settings unit tests (grep `EDITABLE_KEYS`/`render_config`), `tests/api/test_config.py`, `tests/api/test_live_settings.py`, a gate/store reconfigure unit test, `tests/e2e/test_setup_config.py`.

## Tasks & Acceptance

**Execution:**
- [x] `domain/catalog.py`, `settings.py`, `env.example` -- `CardFront`, two settings, validation, editable keys.
- [x] `templates/vocabulary-*-front-explanation.html`, `adapters/anki/manifest.py` -- per-language front variants.
- [x] `setup_gate.py`, `store.py`, `app.py` -- build from settings; live manifest swap on save.
- [x] `features/config/service.py`, `config-form.js`, `setup.js` -- selects; plan re-read after save.
- [x] Tests covering every I/O matrix row; docs.

**Acceptance Criteria:**
- Given `CARD_FRONT_FR=explanation` saved and Setup applied, when a French Vocabulary Produce or Write card is shown in Anki, then the front prompts with the item's Hint and does not show the Russian meaning, while English cards are unchanged.
- Given the full test suite and linters, when they run, then they pass.

## Implementation Notes

- No `make check` target exists: verified with `make lint` and `make test` (2300 passed).
- `env.example` carries the keys as live `CARD_FRONT_EN=translation` / `CARD_FRONT_FR=translation` lines under a comment: `render_config` and `test_update_config` require every editable key as a `KEY=` line.
- `SetupService.start_refresh()` now cancels a refresh still running before starting another, so a save mid-refresh leaves no orphaned task reading against the replaced manifest.
- `setup.js` re-reads the plan after a save except while an apply runs (the run's own re-read follows).
- `pyproject.toml` needs no change: uv_build ships every file under the package; the built wheel contains both `-explanation` templates.

## Plan Change Log

## Review Triage Log

Pass 1 (quick): high 0, medium 1, low 4, false 0, maybe-false 0.

| Verdict | Route | Finding | Evidence / action |
|---|---|---|---|
| medium | patch | A preview/apply started on the old manifest sets the gate READY after `reconfigure` | Verified store.py `setup_preview`/`setup_apply` capture `manifest` once and call `_set_gate` after the lock; `reconfigure` takes no lock. Set the gate only when the run's manifest is still current. |
| low | patch | `configSaved` re-read dismisses the last apply's result banner on any save; view null forces "list" | Verified `reread(null)` always ends in `show("list")`. Re-read only from "list" or "result" (passing `state.result`). |
| low | reject | Saving config while this screen's own apply runs never re-reads the plan | Verified `apply()` success shows result without `reread`. Saving mid-apply is rare, the fix adds a branch, and the gate side is covered by the store patch; a reload shows the repair. |
| low | patch | Native-language paragraph stranded at the end of "Card fronts" in docs/configuration.md | Verified at the section end. Move it back. |
| low | patch | Keys table lists CARD_FRONT_* before NATIVE_LANGUAGE | Verified; table follows `EDITABLE_KEYS` order otherwise. Reorder. |

## Design Notes

Card templates live in Anki, so the setting reaches the cards through Setup like any other template change. Making the manifest a function of the setting keeps one source of truth: Setup's diff/Repair does the writing, and until Apply the gate reports `needs_setup` exactly as for any other drift.

## Verification

**Commands:**
- `make check` -- expected: lint and all tests pass.
- `git diff --stat src/language_lab/adapters/anki/templates` -- expected: only the two new `-explanation` files.
