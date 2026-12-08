---
title: 'Choose the native language (Russian by default) from 20 supported languages'
type: 'feature'
ticket: ''
created: '2026-12-08'
status: 'built'
baseline_revision: '31475dec117573753140b8005a9078b616794ba3'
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

**Problem:** The learner's native language is hard-wired to Russian: every LLM prompt asks for Russian meanings, examples and explanations, and the UI says "Russian meaning". Speakers of other languages can't use the app.

**Approach:** Add a `NATIVE_LANGUAGE` setting (a language code, default `ru`) chosen on Setup → Configuration from a fixed list of 20 languages that Claude handles well, never English or French, always Ukrainian. The LLM prompts and the UI labels use the chosen language; Anki keeps its schema exactly as it is and simply stores native-language text in the existing fields.

## Boundaries & Constraints

**Always:** The list, in order: ru Russian, uk Ukrainian, es Spanish, pt Portuguese, it Italian, de German, pl Polish, nl Dutch, cs Czech, tr Turkish, ar Arabic, hi Hindi, bn Bengali, id Indonesian, vi Vietnamese, th Thai, zh Chinese (Simplified), ja Japanese, ko Korean, sw Swahili. Default `ru`; a blank value means the default. `NATIVE_LANGUAGE` is a live key (applies on Setup save, no restart). The process env still overrides the file. Existing `.env` files without the key keep working as Russian. With `ru`, prompts carry the same meaning as today.

**Never:** No change to Anki note types, field names (`Russian`, `RussianAlternatives`, `ExampleRussian`), templates, CSS, decks, manifest or migrations. No rename of JSON wire keys or domain fields (`russian`, `russianAlternatives`, `exampleRussian`). No translation of the UI itself (it stays English). No change to the model evaluator's prompts, datasets or judge (they stay Russian). No English or French in the list. No existing card content rewritten.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Default | `.env` has no `NATIVE_LANGUAGE` | Russian everywhere, as today | — |
| Switch | Setup save `NATIVE_LANGUAGE=uk` | `restartRequired: false`; next Draft/grammar/examples/translate prompt asks for Ukrainian; UI labels say "Ukrainian meaning" after the save | — |
| Unknown code | PUT `NATIVE_LANGUAGE=en` or `xx` | 422, nothing written | Per-field error on `NATIVE_LANGUAGE` |
| Blank | `NATIVE_LANGUAGE=` | Russian | — |
| Anki save | Item saved under `uk` | Ukrainian text stored in the `Russian`/`RussianAlternatives`/`ExampleRussian` fields; note type unchanged | — |

</frozen-after-approval>

## Code Map

- `src/language_lab/domain/catalog.py` -- home of `Language`/`LOCALES`; add `NATIVE_LANGUAGES: dict[str, str]` (code → English name, list order above) and `DEFAULT_NATIVE_LANGUAGE = "ru"`.
- `src/language_lab/settings.py` -- add `native_language: str = Field("ru", validation_alias="NATIVE_LANGUAGE")`; blank → default (extend `_blank_speech_value_is_default` or a sibling validator); validator rejects codes not in `NATIVE_LANGUAGES` with a message listing none of the input. Add `"NATIVE_LANGUAGE"` to `EDITABLE_KEYS` (first). Not in `RESTART_KEYS`.
- `src/language_lab/env.example` -- new commented `NATIVE_LANGUAGE=ru` block near the top (the template must contain every editable key; `render_config` requires it).
- `src/language_lab/adapters/openrouter/__init__.py:67-157` -- the five prompts hard-code "Russian". Make them templates filled with the native language's English name; `OpenRouterLlm.__init__` gains `native_language: str = "Russian"` (a name), stored and used to build system prompts; `_example_choices_prompt` says `f"{name} meaning: …"`. Keep schema keys (`russian`, …) and explain in the prompt that those keys hold the native-language text (e.g. "- russian: the one {name} meaning …"). Evals construct `OpenRouterLlm` without the arg → still Russian.
- `src/language_lab/app.py:342-390` `build_providers` -- pass `native_language=NATIVE_LANGUAGES[settings.native_language]`; `apply_settings` (:516) already rebuilds the llm, so a save applies live. `/api/capabilities` (:498) -- add `nativeLanguage: {code, name}` from the current settings (keep `pronunciation`); update return type and docstring; track current settings in `apply_settings`.
- `src/language_lab/features/config/service.py` -- `Suggestions` gains `nativeLanguages: [{id, label}]`.
- `src/language_lab/static/api.js:65-75` -- capabilities comment; fallback on failed read includes `nativeLanguage: {code: "ru", name: "Russian"}`.
- `src/language_lab/static/router.js:93` -- capabilities default and `refreshCapabilities()`; publish the native language via a new tiny module `static/native-language.js` (`nativeLanguage()` getter + setter) set before first render and on refresh.
- `static/screens/config-form.js` -- new group "Language" first, field `["NATIVE_LANGUAGE", "Your language", "nativeLanguage"]`: a plain `<select>` of `suggestions.nativeLanguages` (current value appended if unknown, like `provider`); after a live save refresh capabilities (already done).
- UI labels to make dynamic (compute at mount, not module load): `screens/make-item.js:32,41,77,83,88`, `screens/item-detail.js:125-126`, `screens/items.js:31,181`, `screens/captures.js:1253` (`lang` = code; also `dir="auto"` for Arabic). Comments elsewhere may keep saying Russian.
- `docs/configuration.md`, `README.md` -- document `NATIVE_LANGUAGE` and the list; note Anki fields keep their `Russian*` names.
- Tests: `tests/integration/test_openrouter_llm.py`, `test_openrouter_helpers.py` (replay transport; assert prompt text), `tests/api/test_config.py`, `tests/api/test_live_settings.py` (monkeypatch pattern), `tests/api/test_app.py` (capabilities shape), `tests/e2e/test_setup_config.py`, `tests/e2e/test_make_an_item_directly.py` / `test_item_detail.py` (labels), `tests/unit/test_anki_manifest.py` (must stay green untouched). Settings unit tests: grep `tests/unit` for `EDITABLE_KEYS`/`render_config`.

## Tasks & Acceptance

**Execution:**
- [x] `domain/catalog.py`, `settings.py`, `env.example` -- the list, the setting, validation, editable key.
- [x] `adapters/openrouter/__init__.py` -- prompts parameterised by native language name.
- [x] `app.py`, `features/config/service.py` -- wire setting into `build_providers`, capabilities, suggestions.
- [x] `static/native-language.js`, `api.js`, `router.js`, `config-form.js`, `make-item.js`, `item-detail.js`, `items.js`, `captures.js` -- selector and dynamic labels/lang.
- [x] Tests: unit (settings default/blank/invalid/en/fr rejected, list has 20 codes incl. uk, excl. en/fr), integration (each of the five prompts names the chosen language; default is Russian), api (config round-trip, live apply changes next prompt, capabilities shape, 422 for `en`), e2e (Setup dropdown saves; Make an Item shows "Ukrainian meaning" after switching).
- [x] `docs/configuration.md`, `README.md` -- document it.

**Acceptance Criteria:**
- Given `NATIVE_LANGUAGE=uk` saved on Setup, when a Draft is generated, then the OpenRouter request's system prompt asks for Ukrainian, without a restart.
- Given any native language, when Setup previews Anki changes, then it reports no note-type, field or template changes.
- Given the full test suite and linters, when they run, then they pass.

## Implementation Notes

- Prompts: each system prompt is a `{native}` template; with Russian it renders byte-identical to the baseline (checked against 31475de). A non-Russian prompt gets one appended note saying the `russian*` keys hold text in that language. `OpenRouterLlm(native_language=...)` defaults to "Russian", so the evaluator is unchanged.
- Capabilities track the Settings last applied (`applied` in `create_app`), so `nativeLanguage` follows a Setup save even when the llm is injected (tests).
- Validation is strict: codes are matched as-is (lowercase); `UK` or `Ukrainian` is refused. The 422 message lists the codes, never the input.
- UI: `fieldsOf(category)`, `customHint()`, `requiredReason()` (make-item.js) and `groups()` (item-detail.js) are built per call. Native-language inputs and list text get `lang=<code>` and `dir="auto"` via `markNative`. The Items search placeholder keeps "English" as before ("Search English or <native>").
- Setup dropdown: a blank saved value shows "Russian (default)"; an unknown saved code is offered as itself.

## Plan Change Log

## Review Triage Log

Pass 1 (quick): high 0, medium 1, low 4, false 0, maybe-false 0.

| Verdict | Route | Finding | Evidence / action |
|---|---|---|---|
| medium | patch | config-form save doesn't await `refreshCapabilities()` | Verified config-form.js:418 calls it un-awaited, banner at :426 shows "Saved and applied."; a fast navigation mounts with the old name. Await before the banner. |
| low | patch | `apply_settings` sets `applied` before `build_providers` | Verified ordering in app.py; a raise would split labels from prompts. Move assignment after rebuild. |
| low | patch | Native text in example choices, CEFR examples, compare panel, duplicate card lacks `lang`/`dir` | Verified example-choices.js:79, captures.js:695, make-item.js:667,771 build plain elements. Wrap with `markNative`. |
| low | patch | Duplicate `@pytest.mark.p0` in test_live_settings.py | Verified at :146-147. Drop one. |
| low | patch | docs/configuration.md "Applied at once" lines overlong | Verified line 76 exceeds the file's width. Rewrap. |

## Design Notes

The list is Anthropic's published multilingual-support languages minus English and French (Spanish, Portuguese, Italian, German, Arabic, Chinese, Korean, Japanese, Hindi, Bengali, Indonesian, Swahili), plus Russian and Ukrainian, plus widely spoken languages Claude handles well (Polish, Dutch, Czech, Turkish, Vietnamese, Thai). Settings stores a code, not a name, so labels can change without breaking `.env` files.

## Verification

**Commands:**
- `make check` (or the repo's lint + `uv run pytest`) -- expected: all pass.
- `git diff --stat src/language_lab/adapters/anki` -- expected: empty.
