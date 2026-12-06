---
title: 'Progress tab: learning statistics read from Anki'
type: 'feature'
ticket: ''
created: '2026-12-05'
status: 'built'
baseline_revision: '1d097b09d79dd4436e5b66009e4c75894583dde5'
route: 'full'
route_source: 'auto'
risk: 'low'
review: 'quick'
review_source: 'pinned'
lenses_ran: ['quick']
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** The user can't see where they stand: how many Items they are learning per Language, how many are Vocabulary vs Sentences, and what stage each is at. Anki holds the card states but LanguageLab shows none of it.

**Approach:** A new read-only Progress screen (Main nav tab, route `/progress`) backed by `GET /api/progress`. One AnkiStore read gathers card states of every Item note type under one lock hold; a pure domain function turns them into per-Language, per-Category Item counts by stage plus a per-Exercise card breakdown.

**Decisions (2026-12-05):**
- Item stages: Not started / Learning / Young / Mature / Paused, judged over the Item's unsuspended Study cards (Understand, Produce, Write, Example); Pronounce is left out of the stage and shown only in the per-Exercise card table (see Design Notes).
- The full plan is kept (~2,000 tokens) as one cohesive feature.

## Boundaries & Constraints

**Always:** Reads only, through `client.invoke` under one lock hold, not gated (AD-19). Queries only from `query.py` exact manifest scopes (AD-4). Classification lives in a pure domain module, unit tested. Anki is the only source (AD-13): nothing stored by LanguageLab. Mature = review card with interval ≥ 21 days (Anki's own threshold).

**Never:** Write to Anki. Add fields, tags, decks or settings. Count Captures or French Reading Rules. Add charts libraries (no Node, NFR-11) — plain DOM, existing tokens/classes.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| HAPPY | Items in both Languages/Categories | per Language → per Category: `items`, `stages` counts, `exercises` (per Exercise: new/learning/young/mature/suspended) | No error expected |
| EMPTY | no Items | all counts 0; screen says "No Items yet" per Language | No error expected |
| LOCKED | new Item, Understand never answered | stage `notStarted`; its suspended Produce/Write count as `suspended` in exercises | No error expected |
| PAUSED | all Study cards of an Item suspended by the user | stage `paused` | No error expected |
| NO_EXAMPLE | Vocabulary without Example card / any Sentence | Example exercise counts only existing cards | No error expected |
| RELEARN | card `type` 3 (relearning) or 1 | counts as `learning` | No error expected |
| BURIED | `queue` -2/-3 | classified by `type`/`interval`, not suspended | No error expected |
| ANKI_DOWN | Anki unreachable / busy | 503 `anki_unavailable` / `anki_busy` envelope | Inline alert with Try again |
| MALFORMED | `cardsInfo` entry missing an int key | `anki_unavailable` | same alert |

</frozen-after-approval>

## Code Map

- `src/language_lab/adapters/anki/manifest.py` -- `EXERCISE_BY_ORD`, `STUDY_ORDS`, `PRONOUNCE_ORD`, `EXAMPLE_ORD`, `item_note_type(lang, cat)`: reuse; don't change.
- `src/language_lab/adapters/anki/query.py` -- `note_query(manifest, note_type)`: `findCards` with it returns every card of the note type. No new query needed.
- `src/language_lab/adapters/anki/store.py` -- pattern to copy: `pronunciation_queue` (findCards per scope → one `cardsInfo`, `_id_list`, `_present_entries`, `is_int` validation, `_require_manifest`, `self._lock.hold()`). `_SUSPENDED_QUEUE` from `setup_gate.py`. Add the module-docstring paragraph like every other use case.
- `src/language_lab/ports/anki_store.py` -- add the method + header mention; `tests/unit/test_anki_store_port.py` checks port/fake/adapter signatures match.
- `tests/fakes/anki_store.py` -- `FakeAnkiStore`: add the method; returns `self.progress_report` when set, else every stored `items` Item as `notStarted` with Study cards new.
- `src/language_lab/features/pronunciation/{service,routes}.py` -- shape for a small feature (router factory taking a service); `app.py` ~L462–471 `include_router` list.
- `src/language_lab/static/index.html` -- Main nav + Menu sheet rows (`data-area`); `router.js` `ROUTES` (~L50) and `areaOf` comment; screens are `import("./screens/<name>.js")`, `mount` returns unmount. `screens/help.js` is the simplest screen pattern (`element` from `dom.js`, `setup-card` sections). `api.js` `request()` helpers; `errorMessage`.
- `src/language_lab/static/css/studio.css` -- `.setup-card`, `.readiness-tiles` (~L746) reusable for stage tiles; add a small table style.
- `tests/support/anki_state.py` -- in-memory Anki: `Card` has `suspended`, `reviewed`, `flags`; `_card_info` emits `type`/`queue` but no `interval`. Extend `Card` with `interval: int = 0` and `learning: bool = False` (type/queue 1), emit `"interval"`; existing behaviour unchanged by default.
- `tests/support/navigation.py` -- `DESTINATIONS`/`AREAS` drive nav e2e tests; add PROGRESS.
- `src/language_lab/static/screens/help.js` -- add one line pointing to Progress.

## Tasks & Acceptance

**Execution:**
- [x] `src/language_lab/domain/progress.py` -- `CardState`, `Stage` enums; `CardRecord(note, ord, type, queue, interval)`; `card_state()`, `item_stage(cards)`, `summarize(category, cards) -> CategoryProgress`; `LanguageProgress`; `.wire()` camelCase -- pure logic, testable.
- [x] `tests/unit/test_progress_domain.py` -- every I/O matrix classification row, stage precedence, mature threshold 20/21.
- [x] `src/language_lab/ports/anki_store.py` + `store.py` -- `async def progress(self) -> tuple[LanguageProgress, ...]`: per Language, per Category `findCards(note_query)` + one `cardsInfo` for all, validated, then `summarize`.
- [x] `tests/support/anki_state.py` + `tests/integration/test_anki_progress.py` -- simulator interval/learning; adapter counts, only `findCards`/`cardsInfo` sent, no writes, exact queries, malformed → `anki_unavailable`, refused → unavailable.
- [x] `tests/fakes/anki_store.py` -- fake `progress`.
- [x] `src/language_lab/features/progress/{__init__,service,routes}.py` + `app.py` -- `GET /api/progress`.
- [x] `tests/api/test_progress.py` -- body shape over the fake; one test through the real adapter over the simulator; Anki-down envelope.
- [x] `static/index.html`, `router.js`, `api.js` (`getProgress`), `screens/progress.js`, `css/studio.css`, `screens/help.js` -- Progress tab: per Language a card with total Items, stage tiles, Vocabulary/Sentences split, per-Exercise table; loading state; error alert with Try again.
- [x] `tests/support/navigation.py`, `tests/e2e/test_progress.py` -- nav reaches Progress at phone/desktop; counts render from a seeded fake; error + retry.

**Acceptance Criteria:**
- Given Items in Anki, when the user opens Progress, then each Language shows total Items and counts per stage, split by Vocabulary and Sentences, matching Anki's card states.
- Given the Progress screen, when the user looks at a Language, then a per-Exercise table shows new/learning/young/mature/suspended card counts.
- Given Anki is not running, when the user opens Progress, then an inline alert explains it and Try again reloads.
- Given Setup is not done, when the user opens Progress, then it still loads (not gated).

## Implementation Notes

- `CardRecord` carries an `Exercise` (mapped from the ord in the adapter) rather than a raw ord, so the domain imports no adapter code; ords the manifest doesn't declare are ignored.
- Six nav pills overflowed the header between 600 and ~660px: a 600–719px media query tightens pill padding and gap.
- `.progress-card` already exists (Setup's spinner), so the Language card uses `.progress-language`.
- Review fix: `paused` is checked before `notStarted`, per the frozen PAUSED row.

## Plan Change Log

## Review Triage Log

**Pass 1 (quick):** high 0 / medium 0 / low 3 / false 0 / maybe-false 0.

| # | Finding | Verdict | Route | Evidence / action |
|---|---------|---------|-------|-------------------|
| 1 | `item_stage` checks `notStarted` before `paused`, so a never-started Item with every Study card suspended reads Not started, contrary to the frozen PAUSED row | low | patch | Confirmed in `domain/progress.py`; the frozen matrix row is unconditional and outranks the Design Notes order. Fix is a reorder (direct correction): paused first; test updated. |
| 2 | A locked Item whose Understand card graduated shows Young/Mature while Produce/Write are still lock-suspended | low | reject | Real but rare: `unlock_answered_items` runs after every OK Sync (startup + every 5 min, `features/sync/scheduler.py`), and Understand unlocks on its first answer, well before it can reach review type. Only happens if LanguageLab is off for days. Telling lock suspension apart needs a tag read (`notesInfo`), more than a direct correction. |
| 3 | Simulator `Card.learning` answers type 1 in `cardsInfo` but `_find_notes`' `-is:new` stand-in still uses `reviewed` only | low | patch | Confirmed in `tests/support/anki_state.py`; no current test hits it (all set `reviewed` too). One-line fix: learning counts as not new. |

## Design Notes

Item stage over its **unsuspended Study cards** (ords 0, 1, 2, 4; Pronounce excluded — it is optional and may be excluded):
`paused` no unsuspended Study card → `notStarted` Understand card still new → `learning` any of them new or in (re)learning → `young` all in review, some interval < 21 → `mature` all in review, interval ≥ 21.
Card state: `queue == -1` → suspended; `type 0` new; `type 1/3` learning; `type 2` young/mature by `interval`.

## Verification

**Commands:**
- `make test-fast` -- expected: all pass
- `uv run pytest tests/e2e -k "progress or navigation or help"` -- expected: all pass
- `uv run ruff check . && uv run ruff format --check .` -- expected: clean
