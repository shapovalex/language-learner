---
title: 'Default speech model eleven-v4 with the jessica voice'
type: 'feature'
ticket: ''
created: '2026-12-08'
status: 'built'
baseline_revision: 'ec05785e66e53b9f94efcc5f600541cd1b7efe6c'
route: 'oneshot'
route_source: 'pinned'
risk: 'medium'
review: 'quick'
review_source: 'pinned'
lenses_ran: ['quick']
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** The default OpenRouter speech model is `microsoft/mai-voice-2.1` with Harper/Soleil voices; the user wants ElevenLabs `elevenlabs/eleven-v4` (quality) as the default, with `jessica` as the default English voice.

**Approach:** Change `DEFAULT_TTS_MODEL`, `DEFAULT_EN_VOICE` (`jessica`) and `DEFAULT_FR_VOICE` (`alice`, the catalog's existing eleven-v4 French voice; MAI voices do not exist on eleven-v4) in settings; make eleven-v4 the catalog's default entry and keep mai-voice-2.1 as a plain quality suggestion; update the env template, docs and tests.

</frozen-after-approval>

## Tasks & Acceptance

**Execution:**
- [x] `src/language_lab/settings.py` -- new default constants
- [x] `src/language_lab/model_catalog.py` -- eleven-v4 entry first, "Default." note, prefills from constants; mai-voice-2.1 keeps literal Harper/Soleil voices
- [x] `src/language_lab/env.example`, `docs/configuration.md` -- new defaults
- [x] `tests/**` -- fakes list `jessica` for eleven-v4; tests that assume default voices follow the new defaults

**Acceptance Criteria:**
- Given no speech keys in the environment, when Settings load, then the TTS model is `elevenlabs/eleven-v4`, English voice `jessica`, French voice `alice`.
- Given a fresh `.env` from the template, when Setup opens, then the speech model shows eleven-v4 and English voice shows jessica.

## Implementation Notes

Oneshot: a defaults change across constants, template, docs and tests; no new behaviour.

- French default is `alice`: the user named only the English voice, and MAI voices don't exist on eleven-v4; `alice` was already the catalog's eleven-v4 French prefill.
- eleven-v4-turbo keeps its `sarah`/`alice` prefill; only the default entry changed.
- `jessica` is not verified against OpenRouter's live eleven-v4 voice list (the recorded fixture has eleven-v3 only, where `jessica` exists). If OpenRouter doesn't offer it, the picker falls back to the first voice.
- Tests: two API tests replay the recorded OpenRouter list (MAI + eleven-v3), so they pin `microsoft/mai-voice-2.1`; Setup e2e tests now expect eleven-v4's untagged voices; the custom-ID e2e test uses eleven-v3 (added to the fake), since eleven-v4 is now in the catalog.

## Review Triage Log

Quick review, 5 findings: 0 high, 0 medium, 4 low (patched), 0 false. Plus 1 bookkeeping item (patched).
- low, patch: no e2e assertion that Setup's speech model is eleven-v4 -- added to test_voice_dropdowns_list_the_saved_models_voices.
- low, patch: docs TTS_FR_PROVIDER row implied OpenRouter has no fr-CA voices; ElevenLabs untagged voices are offered for fr-CA -- reworded.
- low, patch: fixture README called MAI the default -- corrected.
- low, patch: catalog quality order (v4, mai, turbo) differed from docs/template (v4, turbo, mai) -- catalog reordered.
- bookkeeping, patch: plan checkboxes/status -- updated.

## Verification

**Commands:**
- `uv run pytest` -- expected: all pass
