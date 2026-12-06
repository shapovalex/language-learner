---
title: 'Optional Azure: OpenRouter text-to-speech, pronunciation only with Azure'
type: 'feature'
ticket: ''
created: '2026-12-05'
status: 'built'
baseline_revision: 'c876cda7e5667df17eb4dd3f63986d5b6ac68c33'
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

**Problem:** A new user must get an Azure Speech key before the app is useful, because all speech (reference audio, example audio) comes from Azure. That is a barrier when sharing the app.

**Approach:** Each language (English, French) gets its own configured speech provider, `openrouter` or `azure`, and its own default voice in that provider. OpenRouter speech uses `POST /api/v1/audio/speech` with the existing OpenRouter key and one configurable OpenRouter TTS model. Azure becomes optional: pronunciation assessment always uses it, and speech uses it only for a language whose provider is set to `azure`. When Azure is not configured, the Pronunciation section and the item's "Practise pronunciation" toggle are hidden, and the pronunciation API refuses requests with a clear error.

**Decisions (from the user, 2026-12-05):**
- Provider and default voice are settings per language: `TTS_EN_PROVIDER`, `TTS_EN_VOICE`, `TTS_FR_PROVIDER`, `TTS_FR_VOICE`.
- Defaults: provider `openrouter` for both. The OpenRouter TTS model defaults to `microsoft/mai-voice-2.1`. Default voices are `en-US-Harper:MAI-Voice-2.1` and `fr-FR-Soleil:MAI-Voice-2.1`. fr-CA has no OpenRouter voice, so French defaults to fr-FR; Canadian voices remain available by setting `TTS_FR_PROVIDER=azure`.
- Keep the whole plan in one PR rather than splitting it.

## Boundaries & Constraints

**Always:** Audio stays MP3 (`response_format: "mp3"`, then `validate_mp3`) so Anki media and `media_name` are unchanged. The OpenRouter key is the only key the first-start prompt requires. Voices stay per-locale for the existing voice picker. The picker's choice order is: the voice stored on the device, then the configured default voice for the language, then the first voice offered (`chooseVoice` in `static/reference-audio.js`). Example audio generated server-side uses the voice the request names, as it does today.

**Never:** No config-editing UI, no curated model lists, no Help pages, no Mac-mini wording cleanup beyond the strings this change rewrites (those are deferred goals). Don't touch the pre-generated reading-rules audio or `scripts/generate_reading_rules_audio.py`. No pcm/wav→mp3 transcoding.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| TTS happy path | provider `openrouter`, key set, voice valid | MP3 bytes from `/audio/speech` stored as today | No error expected |
| Azure provider for one language | `TTS_FR_PROVIDER=azure`, Azure keys set | French voices and audio come from Azure; English still uses OpenRouter | — |
| Azure provider without Azure keys | `TTS_FR_PROVIDER=azure`, no Azure key | French voices/preview fail; readiness shows a failing speech tile naming French | `TTS_FAILED` |
| Bad provider value | `TTS_EN_PROVIDER=foo` | Settings load fails at startup, naming the key | startup error, as other invalid settings |
| Default voice not offered | `TTS_EN_VOICE` names a voice missing from the list | picker uses the first voice offered | — |
| No OpenRouter key | key empty | `/api/audio/voices` and `/preview` fail | `TTS_FAILED`, as Azure-missing behaves today |
| Model has no locale-tagged voices | e.g. `elevenlabs/eleven-v3` | every voice is offered for every locale of the language | — |
| Azure absent | key or region empty | `/api/capabilities` → `{"pronunciation": false}`; nav lacks Pronunciation; toggle hidden | `/api/pronunciation/*` → 409 `PRONUNCIATION_UNAVAILABLE` |
| Azure present | key and region set | Pronunciation works as today | unchanged |
| Bad model / non-MP3 reply | model rejects mp3 or returns garbage | — | `TTS_FAILED` with the model ID in the log |

</frozen-after-approval>

## Code Map

- `src/language_lab/ports/speech.py` -- `Speech` protocol mixes `voices`/`synthesize`/`assess`. Split into `Tts` (voices, synthesize) and `Assessor` (assess).
- `src/language_lab/adapters/azure/__init__.py` -- `AzureSpeech`. Keep `assess` and drop TTS use from the app. The class may keep `voices`/`synthesize` so its integration tests stay valid.
- `src/language_lab/adapters/openrouter/__init__.py` -- `OpenRouterLlm` pattern (Bearer header, `httpx.AsyncClient`, `transport=` for tests, `aclose`). New `OpenRouterSpeech` sits alongside it in a new `adapters/openrouter/speech.py`.
- Voice list -- `GET https://openrouter.ai/api/v1/audio/speech/models`: `data[].id` and `output_modalities[type=speech].supported_parameters.voice.values`. MAI voices look like `fr-FR-Marc:MAI-Voice-2.1`, so the locale is the part before the 3rd `-`. Cache the result per process.
- `src/language_lab/domain/audio.py` -- `Voice(name, locale, display_name)`, `validate_mp3`, `MAX_AUDIO_BYTES`. Reuse.
- `src/language_lab/domain/catalog.py:30` -- `LOCALES` (en-US; fr-CA, fr-FR).
- `src/language_lab/settings.py:31-76` -- `NECESSARY_KEYS`. Add `openrouter_tts_model`.
- `src/language_lab/env.example` -- template plus first-start text.
- `src/language_lab/app.py:297-400,446-490` -- `create_app(... speech=)` wiring, readiness flags, health route, first-start prompt.
- `src/language_lab/features/setup/service.py:163-191` + `static/screens/setup.js:28-45` -- readiness `azure` check.
- `src/language_lab/features/audio/service.py`, `features/items/service.py:75-141` -- TTS consumers.
- `src/language_lab/features/pronunciation/{routes,service}.py` -- assessment consumers.
- `src/language_lab/static/router.js:44,146-149`, `static/screens/item-detail.js:60-62,170`, `static/api.js` -- nav, toggle, API client.
- Tests: fakes `tests/fakes/speech.py`; support `tests/support/{audio,app_env,assessment,live_server}.py`, `tests/support/fixtures/{settings,live_server}.py`. Expectations to update: `tests/unit/test_setup_config.py`, `test_settings_load.py:353-413`, `tests/integration/test_startup_config.py:56`, `test_release_wheel.py:91`, `tests/api/test_setup_readiness.py`, `tests/e2e/test_setup_readiness.py`, `tests/api/test_app.py:140`.
- Docs: `README.md:19`, `docs/{install,configuration,setup,development,anki}.md`, `tests/README.md`. `tests/unit/test_docs_consistency.py` requires a `configuration.md` row for every Settings key.

## Tasks & Acceptance

**Execution:**
- [ ] `ports/speech.py` -- split into `Tts` and `Assessor` -- TTS and assessment now have separate providers.
- [ ] `features/audio/router.py` (new) or equivalent -- a `Tts` that dispatches by language (locale → language via `catalog.LOCALES`) to the configured provider -- per-language providers.
- [ ] `adapters/openrouter/speech.py` (new) -- `OpenRouterSpeech(api_key, model, transport=)`: `voices(locales)` from the models endpoint, `synthesize` via `/audio/speech` with mp3 then `validate_mp3`, map failures to `TTS_FAILED` -- the new TTS provider.
- [ ] `settings.py`, `env.example` -- add `OPENROUTER_TTS_MODEL`, `TTS_EN_PROVIDER`, `TTS_EN_VOICE`, `TTS_FR_PROVIDER`, `TTS_FR_VOICE` (`Literal["openrouter","azure"]` for providers), with the defaults from Decisions. `NECESSARY_KEYS` = OpenRouter key only. Mark Azure as optional and explain what it enables -- Azure is no longer required.
- [ ] `app.py` -- wire `tts=` and `assessor=`; add `GET /api/capabilities`; first-start prompt asks only for the OpenRouter key -- wiring.
- [ ] `features/pronunciation/*` -- 409 `PRONUNCIATION_UNAVAILABLE` when Azure is absent -- server-side guard.
- [ ] `features/setup/service.py`, `static/screens/setup.js` -- the azure tile becomes informational ("Pronunciation assessment off — add Azure Speech key to enable") and doesn't count as a failure. It does fail when a language's provider is `azure` and Azure is not configured -- readiness no longer demands Azure unless a language needs it.
- [ ] `static/api.js`, `router.js`, `screens/item-detail.js` -- fetch capabilities once; hide the Pronunciation segment and toggle; route `/{lang}/pronunciation` shows a "not available" note -- UI hiding.
- [ ] `features/audio/routes.py`, `static/reference-audio.js` -- `/api/audio/voices` adds a `default` field (the configured voice); `chooseVoice` tries the stored voice, then `default`, then the first voice -- configured default voice; old stored Azure names fall through.
- [ ] Tests -- `FakeTts`/`FakeAssessor`, an `OpenRouterSpeech` replay test (MockTransport), the I/O matrix rows, updated expectations listed in Code Map -- coverage.
- [ ] Docs -- Azure optional, new key row, prompt text -- docs consistency.

**Acceptance Criteria:**
- Given a fresh install with only an OpenRouter key, when the user makes an item and previews audio, then they hear speech and the item saves with MP3 audio in Anki.
- Given `TTS_FR_PROVIDER=azure` and Azure keys, when the user opens the French voice picker, then Azure voices (including fr-CA) are listed, and English still lists MAI voices.
- Given no Azure key, when the user opens a language, then no Pronunciation tab is shown and setup readiness has no failing tile for Azure.
- Given both keys, when the user records a pronunciation attempt, then it is scored as before.
- Given `make test` and `make lint`, when run, then both pass.

## Design Notes

One OpenRouter TTS model serves every language set to `openrouter`; only the voice differs per language. The `Tts` dispatcher builds each provider's adapter once. `AzureSpeech` keeps its `voices`/`synthesize` as the `azure` TTS provider and its `assess` as the `Assessor`.

The capabilities endpoint returns `{"pronunciation": bool}` and stays separate from `/api/health`, so health keeps returning only the version. The UI fetches it once per page load.

## Verification

**Commands:**
- `make test` -- expected: all pass
- `make lint` -- expected: clean

**Manual checks (if no CLI):**
- Run with only `OPENROUTER_API_KEY` set: the voice picker is populated, preview plays, and Pronunciation is absent.

## Review Triage Log

**Pass 1 (quick lens):** high 0, medium 2, low 5, false 0, maybe-false 0. All routed to patch.

| # | Finding | Verdict | Route | Evidence / action |
|---|---------|---------|-------|-------------------|
| 1 | `Settings.azure_configured` is looser than `AzureSpeech` (regex on region) | medium | patch | adapters/azure/__init__.py:16 requires `[a-z0-9-]+`; settings checks only non-empty, so capabilities say true while every attempt fails. Share the rule. |
| 2 | Router and Item detail can disagree after a failed capabilities read | low | patch | api.js resets the cache on failure; the router keeps its first answer. Keep the fallback cached. |
| 3 | No create_app test for mixed providers (FR azure, EN openrouter) | medium | patch | Only LanguageTts with fakes; app.py wiring untested. Add a test. |
| 4 | "fails French only" test never checks English | low | patch | Test body only hits FR. Add an EN assertion. |
| 5 | R-06 leak test omits `/api/capabilities` and new keys | low | patch | tests/api/test_app.py:146 path list. Extend it. |
| 6 | e2e live-server test reads the developer's shell env | low | patch | Builds `Settings(...)` directly with no env clearing. Isolate it. |
| 7 | docs/configuration.md line ~150 chars | low | patch | Rewrap. |
