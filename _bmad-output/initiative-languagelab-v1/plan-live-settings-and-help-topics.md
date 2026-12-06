---
title: 'Apply provider settings without a restart, and a Help screen split into topics'
type: 'feature'
ticket: ''
created: '2026-12-06'
status: 'built'
baseline_revision: '14befb83203b41e1b4009bf357916d9922efd392'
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

**Problem:** (1) Every Setup → Configuration save says "Restart LanguageLab to apply", so changing an API key or a voice provider means walking to the host computer. (2) Help is one long page; the user wants separate topics, with richer learning content.

**Approach:** (1) On a successful save, rebuild the provider adapters (OpenRouter text and speech, Azure speech and assessment) from the saved Settings and swap them in at once; only server/Anki keys still need a restart. (2) Make `/help` an index of topics, each topic its own page at `/help/<topic>`, and write new learning topics: the method and the four skills, retrieval and repetition, memory and sleep, and how to rate an answer.

**Decisions (from the user, 2026-12-06):** Keep both goals in one plan and one PR.

## Boundaries & Constraints

**Always:** Live keys: `OPENROUTER_API_KEY`, `OPENROUTER_MODELS`, `OPENROUTER_TTS_MODEL`, `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION`, `TTS_EN_PROVIDER`, `TTS_EN_VOICE`, `TTS_FR_PROVIDER`, `TTS_FR_VOICE`. Restart keys: `LANGUAGE_LAB_HOST`, `LANGUAGE_LAB_PORT`, `LANGUAGE_LAB_PUBLIC_HOST`, `ANKI_CONNECT_URL`, `ANKI_PREFIX`. Adapters injected into `create_app` (test doubles) are never replaced. Replaced adapters are not closed mid-flight: they close at shutdown. The process env still overrides the file. Help stays static, built with safe DOM APIs, external links `target="_blank" rel="noopener"`. Help copy is plain and friendly, with no jargon, and matches the app as built. Rating guidance: Good = you remembered and could produce it; Hard = you only just remembered; Again (red) = you didn't remember.

**Never:** No hot reload of host, port, allow-list, Anki URL or prefix. No file watcher: only a Setup save applies. No new dependency or Markdown renderer. No change to Anki templates or note types.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Live save | PUT only live keys (e.g. new OpenRouter key) | `{restartRequired: false}`; next Draft uses the new key; banner "Saved and applied." | — |
| Restart key | PUT includes `ANKI_PREFIX` changed | `{restartRequired: true}`; live keys in the same save still applied | Banner "Saved. Restart LanguageLab to apply the server and Anki settings." |
| Azure added | Key + region saved where none were | `/api/capabilities` → pronunciation true; readiness Azure tile ok; Pronunciation nav appears without reload | — |
| Azure removed | Key cleared via provider switch / region blank | Pronunciation unavailable; capability false | Same as no-Azure today |
| Refused save | Invalid value | 422, nothing written, nothing rebuilt | Existing per-field errors |
| Help index | `/help` | `<h1>` Help, links to every topic grouped "Learning" and "Setting up" | — |
| Help topic | `/help/memory` | Topic page, back link to Help, Help nav current | — |
| Unknown topic | `/help/nope` | Help index shown | — |

</frozen-after-approval>

## Code Map

- `src/language_lab/app.py:324-480` `create_app` -- builds `OpenRouterLlm`, `AzureSpeech`, `OpenRouterSpeech`, `LanguageTts`, assessor from Settings; lifespan closes them. Extract that into a builder (e.g. `ProviderSet` + `build_providers(settings, injected)`), keep a mutable current set, and an `apply_settings(new: Settings)` that rebuilds, pushes into services, and retires the old set to a close-at-shutdown list.
- `features/drafts/service.py`, `features/helpers/service.py` (`self._llm`), `features/audio/service.py` (`self._tts`, default voices), `features/pronunciation/service.py` (`self._assessor`, `available`), `features/setup/service.py:171-210` (`_azure`, `_openrouter`, `_azure_languages`) -- add a small `reconfigure(...)` setter to each; `ItemService` shares the one `AudioService`. `/api/capabilities` already reads `pronunciation.available` live.
- `features/config/service.py` -- `ConfigService(path, voices, on_saved=None)`: after `update_config` returns Settings, call `on_saved(settings)`; `restartRequired` = any restart key in `values` whose value differs from the file before the save (`read_config`). `UpdateResult.restartRequired: bool`. Update module docstring. `SavedConfigVoiceCatalog` already reads the saved file live; leave it.
- `settings.py` -- add `RESTART_KEYS` tuple next to `EDITABLE_KEYS`.
- `static/screens/config-form.js` -- banner from `restartRequired`; header comment; on a live apply call a capability refresh. `static/api.js` -- `getCapabilities({ fresh })` drops the cache; `saveConfig` comment. `static/router.js` -- export `refreshCapabilities()` that re-reads and rebuilds the language nav (`languageNav` built ~line 150); add `/^\/help(?:\/([a-z-]+))?$/` → `help`, `{topic}`; update `PRONUNCIATION_OFF` copy (no restart). `static/screens/setup.js:19,50,55` -- drop "restart LanguageLab" from fix copy; re-read readiness after a save if simple.
- `static/screens/help.js` -- rewrite: a `TOPICS` list `{id, group, title, summary, render}`; `mount(root, params)` + `update(params)` shows index or topic. Reuse current `paragraph/steps/externalLink/section` helpers and setup texts, removing "restart".  CSS in `static/css/studio.css:2317+` (`.help-*`), only what the index needs.
- Tests: `tests/api/test_config.py` (`restartRequired: True` assertions at :5,:133; `test_after_a_restart…`), `tests/e2e/test_setup_config.py:24` (`RESTART`), `tests/e2e/test_setup_readiness.py:32`, `tests/e2e/test_help.py` (`SECTIONS` four headings), `tests/support/navigation.py:31`. Fakes in `tests/fakes/`.

## Tasks & Acceptance

**Execution:**
- [x] `settings.py`, `features/config/service.py`, `routes.py` -- `RESTART_KEYS`, `on_saved`, computed `restartRequired`.
- [x] `app.py` + the five services -- provider builder, `apply_settings`, `reconfigure` setters, retire-and-close-at-shutdown.
- [x] `tests/api/test_config.py` + new `tests/api/test_live_settings.py` -- live key → `false` and the next Draft/audio/assessment uses rebuilt adapters (monkeypatch `app_module.OpenRouterLlm` etc. as the existing test does); restart key → `true`; refused save rebuilds nothing; injected doubles survive; capabilities flip on Azure add/remove; retired adapters closed at shutdown.
- [x] `api.js`, `router.js`, `config-form.js`, `setup.js` -- banners, capability refresh, restart copy.
- [x] `tests/e2e/test_setup_config.py`, `test_setup_readiness.py` -- new banner/copy.
- [x] `help.js`, `router.js`, `studio.css` -- topic index and topic pages with the content in Design Notes.
- [x] `tests/e2e/test_help.py`, `tests/support/navigation.py` -- index lists all topics; each topic opens with its heading and a back link; deep link; unknown topic → index; external links rule.
- [x] `docs/configuration.md`, `README.md` -- say which keys apply live and which need a restart.

**Acceptance Criteria:**
- Given a running app, when the user saves a new OpenRouter key on Setup, then the next Draft is generated with it without restarting.
- Given TTS_FR_PROVIDER switched to azure with Azure set, when French audio is generated, then Azure produces it without restarting.
- Given the full test suite and linters, when they run, then they pass.

## Design Notes

Help topics (ids): Learning — `method` "How the method works", `repetition` "Why recall and repetition", `memory` "How memory works, and why sleep matters", `rating` "Rating your answers"; Using LanguageLab — `using` "Using LanguageLab" (today's "How LanguageLab teaches" content); Setting up — `openrouter`, `azure`, `anki` (today's sections, without "restart").

Content outline:
- **method**: comprehension first (comprehensible input, listening/reading), then production (speaking/writing) — you can only produce what you've first understood; recognition is easier than recall, so it builds a base. Skill map: Understand = reading + listening (text with audio → meaning); Example = listening and meaning in context; Produce = speaking (meaning → say it); Write = writing and spelling; Pronounce = pronunciation, scored; Reading Rules (French) = decoding spelling to sound. Why Produce/Write unlock after the first Understand review.
- **repetition**: the testing effect: pulling an answer out of memory strengthens it more than re-reading. Make a real attempt before turning the card, even when unsure; effort ("desirable difficulty") is the point. Spaced repetition: review just before forgetting, at growing intervals.
- **memory**: encoding → short-term → consolidation → long-term; the forgetting curve; each successful recall flattens it. Sleep: the hippocampus replays the day's learning and moves it into long-term storage (deep sleep for facts and words, REM for patterns); this is why spaced reviews across days beat cramming, and why a short daily session beats one long one.
- **rating**: Again (red): you didn't remember, or remembered wrong → see it again soon. Hard: you got it only just, with long effort → shorter next interval. Good: you remembered and could produce it → the normal choice. Easy: instant and effortless → use rarely. Be honest: the schedule is only as good as the ratings.

## Verification

**Commands:**
- `make test` (or `uv run pytest`) -- expected: all pass.
- `make lint` / project lint target -- expected: clean.

## Implementation Notes

- `app.py`: `ProviderSet` + `build_providers(settings, llm=, tts=, assessor=)`; `create_app` keeps the current set and an `apply_settings` closure handed to `ConfigService(on_saved=)`. Every adapter ever built goes on one list closed in order at shutdown (`_close_all`, which closes all and re-raises the first failure).
- `restartRequired` compares each RESTART key in the request with what `config_fields` showed before the save (file value, else default), so re-sending an unchanged value needs no restart.
- `AudioService.preview` and `PronunciationService.attempt` capture the adapter once per request, so a swap mid-request can't mix two adapters.
- Help: the `using` topic is its own group "Using LanguageLab" (Design Notes); `/help/<unknown>` shows the index without rewriting the URL. Help's mount returns a function carrying `update`, as `test_navigation` requires.
- Also updated `env.example`'s header comment (it said every change needs a restart).

## Plan Change Log

## Review Triage Log

Pass 1 (quick): high 0, medium 2, low 4, false 0, maybe-false 0.

| # | Finding | Verdict | Route | Evidence / action |
|---|---------|---------|-------|-------------------|
| 1 | `ConfigService.update` drops a pending restart on a later provider-only save | medium | patch | `before` is the file's value, so a second save reports false while ANKI_PREFIX is still the startup one; made restart sticky per process. |
| 2 | `docs/setup.md:25-27` still says restart after any save | low | patch | File not in diff; reworded. |
| 3 | Docs/env.example say hand edits always need a restart | low | patch | `update_config` merges the whole file, so the next Setup save applies hand-edited provider keys; wording fixed. |
| 4 | Help "Example" bullet calls it a listening card | medium | patch | `vocabulary-example-front.html` shows only `{{ExampleRussian}}`; audio is on the back; copy fixed. |
| 5 | Help route regex sends `/help/`, `/help/Memory` to /captures | low | patch | Regex `[a-z-]+` with no trailing slash; widened so unknown topics reach the index. |
| 6 | Failed capability re-read after save shows Pronunciation as available | low | reject | Needs a failed `/api/capabilities` right after a successful save to the same server — unlikely; fix adds a branch. Server still refuses with a clear message. |
