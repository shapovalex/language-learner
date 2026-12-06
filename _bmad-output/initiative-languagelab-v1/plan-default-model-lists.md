---
title: 'Configuration on the Setup screen, with curated model suggestions'
type: 'feature'
ticket: ''
created: '2026-12-05'
status: 'built'
baseline_revision: '0202a61f6fe7c43ff6eda18b911402243fb359a5'
route: 'full'
route_source: 'auto'
risk: 'high'
review: 'quick'
review_source: 'pinned'
lenses_ran: ['quick']
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** Every setting, model choice included, means hand-editing `.env` with model IDs nobody has vetted for you: the template ships example text IDs (one never evaluated) and no guidance on which are fast or good.

**Approach:** Ship a curated model catalog in the package and a Configuration section on the Setup screen that edits every `.env` value. The text model and the speech model are dropdowns of suggestions labelled like `claude-opus-5.5 (quality)` / `claude-haiku-5.5 (speed)`, plus "Custom…" for any ID. Saving writes the active `.env`; changes apply after a restart.

Decisions (2026-12-05): the text dropdown sets ONE model (`OPENROUTER_MODELS` = that ID). No default profile: the user picks in Setup. Default speech model stays `microsoft/mai-voice-2.1`. The full Setup-screen config work is in this release.

## Boundaries & Constraints

**Always:** Validate the merged values with `Settings` before writing; an invalid save writes nothing and names the key. Write atomically (temp file + rename), mode 0600, keeping comments, order and unknown lines; a key missing from the file is appended. Secrets (`OPENROUTER_API_KEY`, `AZURE_SPEECH_KEY`) are never sent to the browser: the API reports only whether each is set; a blank secret field means "keep". A key set in the process environment shows as read-only ("set by environment"). Values must pass `is_safe_value`. The PUT goes through the existing Origin allow-list. Dev mode keeps the dev-Prefix rule. Catalog text models all scored with no errors in `evals/runs/`; catalog speech models are on OpenRouter's speech list and return MP3.

**Never:** No hot reload or self-restart: the screen says "Restart LanguageLab to apply". `LANGUAGE_LAB_DEV` is not editable. No runtime fetch of rankings or model lists. No Gemini speech models (PCM/WAV only). No change to the voice picker, Azure adapter, or first-start CLI prompt.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Pick suggestion | text model `anthropic/claude-haiku-5.5` | `.env` gets `OPENROUTER_MODELS=anthropic/claude-haiku-5.5`; response says restart required | No error expected |
| Custom model | "Custom…" + `x-ai/grok-5` | Written as given | No error expected |
| Existing multi-model list | `.env` has `a/x,b/y` | Dropdown shows Custom with `a/x,b/y`; saving untouched keeps it | No error expected |
| Blank secret | key field empty | Current secret kept | No error expected |
| Invalid value | port `abc`, or Prefix `LanguageLab` in dev mode | 422 envelope naming the key; file unchanged | Field shows the message |
| Unsafe value | value with `#` or space | 422 naming the key; file unchanged | Field shows the message |
| Env override | `ANKI_PREFIX` set in process env | Field read-only; PUT with that key → 422 | Field shows "set by environment" |
| Speech model change | pick `elevenlabs/eleven-v4-turbo` | Voice fields prefill that model's catalog defaults | No error expected |

</frozen-after-approval>

## Code Map

- `src/language_lab/settings.py` -- `Settings` (aliases = `.env` keys), `is_safe_value`, `render_config` (line-regex replace, reuse its pattern), `create_config` (0600), `describe_errors` (key-named messages, no values), `load_settings`, `active_config_path`. Add `update_config(path, values)` here: the only module touching `.env` (AD-18).
- `src/language_lab/app.py:311` `create_app(settings, …)` -- include the new router; give it the config path (`active_config_path()` default, injectable for tests). `:227-262` Origin allow-list already guards non-GET `/api`. `:532` `main()` unchanged.
- `src/language_lab/features/setup/routes.py` / `service.py` -- pattern for a feature router + service; do not change apply/plan logic.
- `src/language_lab/static/screens/setup.js` (702 lines) -- mount the new section; put the form in a new `screens/config-form.js`. `api.js:51` `request()` for calls; `dom.js` `element`. Replace the "Mac mini" fix copy in `CHECKS` with "this computer".
- `src/language_lab/env.example` -- `OPENROUTER_MODELS=anthropic/claude-opus-5.5` (one model), comments list suggestions.
- `src/language_lab/adapters/openrouter/*` -- unchanged.
- Tests: `tests/unit/test_settings_load.py` helpers; `tests/api/test_setup_*.py` app fixtures; `tests/api/test_host_origin_allow_list.py`; `tests/e2e/` Playwright with `live_server`.

Evidence (quick tier, 120 cases each): opus-5.5 4.34 / 3.2 s; gpt-6.2-sol 4.34 / 2.5 s; gpt-6-luna 4.09 / 3.3 s; gpt-5.6-luna 4.00 / 2.3 s; gemma-4-31b-it 3.79 / 0.9 s; haiku-5.5 3.65 / 3.0 s. Excluded: gpt-6.2-astra (all errors), qwen (≤3.33). AA Speech Arena (read 2026-12-05), MP3 on OpenRouter: eleven-v4-turbo #2 Elo 1346 $40/1M chars; eleven-v4 #4 1339 $80; voxtral-mini-tts-3-0 #21 1211 $13 (voices `en_paul_neutral`, `fr_marie_neutral`); mai-voice-2.1 and -flash unranked (locale-tagged voices).

## Tasks & Acceptance

**Execution:**
- [x] `src/language_lab/model_catalog.py` -- `TextModel(id, lab, tag, note)`, `SpeechModel(id, lab, tag, note, en_voice, fr_voice)`; `TEXT_MODELS`: opus-5.5, gpt-6.2-sol, gpt-6-luna (quality); haiku-5.5, gpt-5.6-luna, gemma-4-31b-it (speed). `SPEECH_MODELS`: mai-voice-2.1 (default), eleven-v4-turbo, eleven-v4 (quality); mai-voice-2.1-flash, voxtral-mini-tts-3-0 (speed). Evidence + read date in the docstring.
- [x] `src/language_lab/settings.py` -- `EDITABLE_KEYS` (every template key but `LANGUAGE_LAB_DEV`), `SECRET_KEYS`; `update_config(path, values) -> Settings`: merge, validate, atomic write.
- [x] `src/language_lab/features/config/{__init__,service,routes}.py` -- `GET /api/config` → `{fields: [{key, value|set, env, secret}], suggestions: {text, speech}, path}`; `PUT /api/config` body `{values}` → `{restartRequired: true}` or 422 envelope (`validation_failed`) naming keys.
- [x] `src/language_lab/app.py` -- wire the router with the config path.
- [x] `src/language_lab/static/screens/config-form.js` + `setup.js` + `api.js` + `css/studio.css` -- grouped form (OpenRouter, Speech, Azure, Anki, Server); model `<select>` with "Custom…" revealing a text input; speech-model change prefills voices; Save → restart banner; per-field errors.
- [x] `src/language_lab/env.example`, `docs/configuration.md`, `docs/setup.md` -- one default text model; "Default models" table with tag and evidence; how to edit from Setup.
- [x] Tests -- `tests/unit/test_model_catalog.py` (unique ids, tags, ≥1 per tag, opus-5.5 present); `tests/unit/test_update_config.py` (comments kept, append missing, 0600, atomic, unsafe/invalid untouched); `tests/api/test_config.py` (one test per matrix row, secrets never in GET, Origin refused); `tests/e2e/test_setup_config.py` (pick suggestion, Custom, save, banner).

**Acceptance Criteria:**
- Given the Setup screen, when the user picks `claude-haiku-5.5 (speed)` and saves, then after a restart Drafts use that model.
- Given any GET of `/api/config`, when inspected, then no secret value appears.
- Given `uv run pytest`, when it runs, then it passes with no network.

## Implementation Notes

- The 422 envelope gained an optional `details` (`AppError(code, details)`, `error_envelope(..., details)`); config refusals carry `details.fields = {KEY: message}`, messages from `describe_errors`-style text, never the value. `api.js` already parsed `details`.
- Env reads stay in `settings.py` (AD-18): `env_overridden_keys`, `read_config`, `config_fields`, `field_errors`, `update_config`. Validation builds `Settings(_env_file=None, **file+updates)` minus env-set keys, so the env still overrides and the dev-Prefix rule applies.
- The GET shows a missing key as its Settings default. The client PUTs only changed fields (secrets only when typed).
- Catalog speech voices read from OpenRouter's speech list on 2026-12-05: mai-voice-2.1-flash `en-US-Harper:MAI-Voice-2.1-Flash` / `fr-FR-Soleil:MAI-Voice-2.1-Flash`; ElevenLabs voices are untagged and multilingual, prefilled `sarah` / `alice`.
- `run_live_server` gained `config_path` (default: a fresh template `.env` in a temp dir) so no E2E test reads or writes the developer's `.env`.
- Readiness fix copy now says "this computer"; `tests/e2e/test_setup_readiness.py` follows.

## Plan Change Log

## Review Triage Log

### Pass 1 (quick) — high 0, medium 1, low 3, false 0, maybe-false 0

| # | Finding | Verdict | Route | Evidence / action |
|---|---------|---------|-------|-------------------|
| 1 | Speech-model change prefills the voice of a language whose provider is azure | medium | patch | `config-form.js` listener sets both voices with no provider check; prefill limited to `openrouter` languages, e2e case added |
| 2 | `update_config` misses `export KEY=` / `KEY = v` / indented lines, appends a duplicate | low | patch | Regex `^KEY=.*$`; dotenv reads those forms. Pattern widened, unit test added. Lower-case-key part rejected: rare, fix adds branching |
| 3 | Unreadable/unwritable `.env` surfaces as generic 500 | low | reject | Real, but the file is user-owned 0600 and the fix needs a new public error code |
| 4 | A refused save may name only the first class of bad keys | low | reject | Real usability gap; every refused key is still named on resubmit; fix adds branching |

## Verification

**Commands:**
- `uv run pytest -q` -- expected: all pass (e2e included where Playwright is installed)
- `uv run ruff check . && uv run ruff format --check .` -- expected: clean

**Manual checks:**
- `LANGUAGE_LAB_DEV=1 uv run language-lab`, open /setup, change the text model, save, check `./.env` and the restart banner.
