---
title: 'Setup screen: voice dropdowns that follow the provider and speech model'
type: 'feature'
ticket: ''
created: '2026-12-05'
status: 'built'
baseline_revision: 'ed9ce6396fb6e996db104d9436439706d6f6c682'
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

**Problem:** On Setup → Configuration, "English voice" and "French voice" are free-text inputs. The user must know the exact voice ID for whatever provider/model is chosen; a wrong ID only fails later, at synthesis time.

**Approach:** Turn both into dropdowns filled from the voices the *currently selected* provider (and, for OpenRouter, the currently selected speech model, suggested or custom) actually offers for that language's locales. A new read-only endpoint lists them live; the form refetches whenever the language's provider or the speech model changes, and keeps "Custom…" as an escape hatch.

## Boundaries & Constraints

**Always:**
- The list reflects the form's unsaved selection (provider select, speech model incl. a typed custom ID), not only what is saved or what the running process was started with.
- Credentials come from the saved config (process env still overrides the file), read at request time — never from the browser; no secret in a request, response, or log line.
- A language whose provider is `azure` lists Azure Neural voices for its locales (EN: en-US; FR: fr-CA, fr-FR); `openrouter` lists that model's voices via the existing locale-tag rules (`voices_for`).
- The currently saved voice stays selected when the new list contains it; otherwise prefer the suggested model's default voice (`enVoice`/`frVoice`) when present, else the first listed voice.
- A value not in the list (or a failed load) shows "Custom…" with the text field holding it, so nothing is silently changed and saving still works.
- An env-set voice field stays read-only.

**Never:**
- No change to how synthesis, the item voice picker, or `/api/audio/voices` behave.
- No hot-reload of the running app's TTS adapters; save still answers "Restart to apply".
- No client-side calls to OpenRouter/Azure.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| OpenRouter model | EN provider openrouter, model `mistralai/voxtral-mini-tts-3-0` | EN dropdown lists that model's voices; picks `en_paul_neutral` | — |
| Azure language | FR provider switched to azure | FR dropdown refetches, lists fr-CA and fr-FR Neural voices grouped by locale | — |
| Custom model | Model "Custom…" with typed ID | Refetch after typing settles (debounced / on change) | Unknown model → voice falls back to Custom… with hint "Couldn't list voices for this choice" |
| Not configured | Azure chosen but key/region not saved, or no OpenRouter key | Voice shows Custom… with the current value and a hint naming what to set and save | Endpoint answers an error envelope; no secret leaked |
| Saved voice still valid | Reload Setup | Saved voice selected in the dropdown | — |
| Stale response | Provider changed twice quickly | Only the latest request's result is applied | Earlier responses ignored |

</frozen-after-approval>

## Code Map

- `src/language_lab/adapters/openrouter/speech.py` -- `OpenRouterSpeech(api_key, model).voices(locales)` already fetches `/audio/speech/models` and filters by locale; reuse as-is (construct per request, `aclose()` after).
- `src/language_lab/adapters/azure/__init__.py` -- `AzureSpeech(key, region).voices(locales)`; reuse as-is.
- `src/language_lab/domain/catalog.py` -- `LOCALES[Language]` gives each language's locales.
- `src/language_lab/settings.py` -- `load_settings(path)`, `active_config_path()`, `azure_speech_configured`; read saved credentials here. `TtsProvider` literal.
- `src/language_lab/features/config/service.py` / `routes.py` -- `ConfigService` (path-resolving), `config_router`; add the voices read here.
- `src/language_lab/app.py:321` `create_app` -- wires `ConfigService(config_path)` at line ~459; add an injectable voice-catalog param (tests must never reach real providers).
- `src/language_lab/static/screens/config-form.js` -- `GROUPS`, `buildField` (model kinds already implement select + Custom…), the speech-model `change` prefill block (~line 211); replace text voice fields and the prefill with the new behaviour.
- `src/language_lab/static/api.js:112` -- `getConfig`/`saveConfig`; add a `getConfigVoices` wrapper beside them.
- `tests/support/live_server.py` `run_live_server` -- pass a fake catalog into `create_app`.
- `tests/fakes/speech.py` -- add a fake voice catalog (per provider/model voice lists, records calls, can fail).
- `tests/api/test_config.py`, `tests/e2e/test_setup_config.py` -- extend; the two existing speech-model e2e tests must keep passing (update the Azure one: pick from list or Custom…).
- Don't touch: `features/audio/*`, `LanguageTts`, item screens, `voice-pref.js`.

## Tasks & Acceptance

**Execution:**
- [x] `src/language_lab/features/config/voices.py` (new) -- `VoiceCatalog` protocol `async list(provider, model, locales) -> list[Voice]` and the default implementation that loads saved settings via `load_settings(path)` and builds a short-lived `OpenRouterSpeech`/`AzureSpeech`; raises `AppError(TTS_FAILED)` (or a clearer "not configured" detail) on failure -- isolates provider I/O behind a seam tests can fake.
- [x] `src/language_lab/features/config/service.py` + `routes.py` -- `GET /api/config/voices?provider=&language=&model=` → `{voices: [{name, locale, displayName}]}`; validate provider ∈ {openrouter, azure}, language ∈ Language, `model` required only for openrouter -- one endpoint the form calls.
- [x] `src/language_lab/app.py` -- `create_app(..., voice_catalog=None)`; default builds the real catalog against `config_path`.
- [x] `src/language_lab/static/api.js` -- `getConfigVoices({provider, language, model})`.
- [x] `src/language_lab/static/screens/config-form.js` -- new `voice` kind: select (optgroup per locale, label `displayName (locale)`) + Custom…; `reload()` driven by its provider field and the speech-model field (incl. custom text, debounced); stale-request guard; loading/failed hint; selection rule from Boundaries; remove the old prefill block; update header comment.
- [x] `tests/fakes/speech.py`, `tests/support/live_server.py` -- fake catalog, injected by default.
- [x] `tests/api/test_config.py` -- endpoint: openrouter + model, azure, missing model → 422, bad provider → 422, catalog failure → error envelope, no secret in response.
- [x] `tests/e2e/test_setup_config.py` -- dropdowns populate; model change refetches and selects default; switching FR to azure lists Azure voices; failure → Custom… keeps value; save writes the chosen voices.
- [x] `docs/configuration.md` / `src/language_lab/env.example` -- one line each that Setup lists voices for the chosen provider/model.

**Acceptance Criteria:**
- Given the Setup screen with an OpenRouter key saved, when the user picks a different speech model, then both OpenRouter-provided voice dropdowns list only that model's voices for their locales and preselect its default voice.
- Given French speech from azure with Azure configured, when Setup loads, then the French dropdown lists Azure fr-CA/fr-FR Neural voices with the saved voice selected.
- Given the voice list cannot be loaded, when the dropdown renders, then it shows Custom… with the existing value and a hint, and saving leaves the value unchanged.
- Given any voices request, when the response and logs are inspected, then no API key appears.

## Implementation Notes

- Failures are `tts_failed` (502); `details` is `{reason: "not_configured", keys: [...]}` when the saved config lacks the provider's key/region, `{reason: "config_unreadable"}` when it can't be loaded. The form turns `not_configured` into "Set and save <keys> to list voices."
- On first load the saved voice is kept exactly (Custom… if unlisted); the saved → model default → first rule applies only after a provider/model change, so opening Setup never changes a value unseen.
- `VoiceCatalog.list` returns a module-level `Voices` alias, since `list` inside the class names the method.

## Plan Change Log

## Review Triage Log

### Pass 1 (quick) — high 0, medium 2, low 3, false 0, maybe-false 0

| # | Finding | Verdict | Route | Evidence / action |
|---|---------|---------|-------|-------------------|
| 1 | AC1/doc say a model change selects its default; code keeps the saved voice first | low | patch | Code follows the frozen Boundaries order (saved → default → first); only `docs/configuration.md` overstates it. Doc reworded. |
| 2 | Value typed/picked while a voices request is in flight is overwritten by the pre-request snapshot | medium | patch | `current` read before `getConfigVoices`, written back on load and failure paths. Read the value at answer time; e2e test added. |
| 3 | Unsaved typed custom voice replaced on provider/model change | low | reject | Follows the frozen selection rule after a change; the change is visible, an old provider's custom ID is usually invalid for the new one, and keeping it needs an extra branch. |
| 4 | `model` query value reaches the `language_lab.tts` log unvalidated (CR/LF log forging) | medium | patch | `OpenRouterSpeech._fail` logs `self._model`, now request-supplied. Reject unsafe models with `is_safe_value` → 422; test added. |
| 5 | A model change sends one request per language (two models-list downloads) | low | reject | Correct behaviour, Setup-only and rare; caching adds complexity. |

## Design Notes

Credentials read from the saved file (not the form) is deliberate: secrets never travel back from the browser, and the Setup flow is "save key → voices appear". The hint on failure tells the user to save the key/region first. Re-reading settings per request (instead of the startup `Settings`) means a freshly saved key works before restart.

## Verification

**Commands:**
- `uv run pytest tests/api/test_config.py tests/e2e/test_setup_config.py -q` -- expected: all pass
- `make test` (or the repo's full suite per `docs/development.md`) -- expected: green
- `uv run ruff check . && uv run ruff format --check .` -- expected: clean

**Manual checks (if no CLI):**
- Run the app, open /setup, switch speech model and FR provider; dropdowns refresh with real voices.
