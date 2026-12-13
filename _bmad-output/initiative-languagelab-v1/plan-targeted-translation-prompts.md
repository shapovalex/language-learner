---
title: 'Targeted, less ambiguous native translations'
type: 'feature'
ticket: ''
created: '2026-12-13'
status: 'built'
baseline_revision: '4fe88583f30d5fe9268e055a50aae049f54dd364'
route: 'oneshot'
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

**Problem:** Translations from English/French into the native language are too broad: "to be fond of" comes back as "любить", which many other words and phrases also translate to, so the card's primary translation does not pin down the Target's meaning.

**Approach:** Tighten every LLM prompt that produces a native translation of a Target so the primary translation is the most specific native equivalent of that exact word or phrase (its nuance, intensity, register and construction), preferring a close idiomatic phrase over a generic hypernym, and keeping broad equivalents for the alternatives. This covers the Captures screen's Capture and translate, Draft generation when creating an Item, and Regenerate when editing an Item.

</frozen-after-approval>

## Implementation Notes

Oneshot: the change is prompt text in one adapter plus the evaluator's matching task text (well under 100 lines).

Translation sites found:
- `adapters/openrouter/__init__.py` `_SYSTEM_PROMPT` (`russian`, `russianAlternatives`) -- used by `llm.generate`: `POST /api/drafts/generate` (Captures → Make an Item, creating new Items) and `POST /api/drafts/regenerate` (Item detail Regenerate, editing).
- `_TRANSLATE_PROMPT` -- `POST /api/helpers/translate`, the Captures (primary) screen's Capture and translate.
- `_EXAMPLE_CHOICES_PROMPT` and `_EXAMPLES_PROMPT` translate whole example sentences (already context-bound); only the sense guidance needs no change.
- `evals/operations.py` task texts for GENERATE_VOCABULARY / GENERATE_SENTENCE / TRANSLATE describe the same contract to the judge and must say the same thing.

Changes: `_SYSTEM_PROMPT` (russian targeted for words/phrases, alternatives ordered closest→broadest, exampleRussian reuses russian) and `_TRANSLATE_PROMPT` in the OpenRouter adapter; matching eval task texts for GENERATE_VOCABULARY and TRANSLATE; two tests in `tests/integration/test_openrouter_native_language.py`. The illustration is labelled "in Russian" so a non-Russian native prompt stays coherent. No schema, wire or UI change: all three screens reach these two prompts.

## Verification

**Commands:**
- `make lint` -- expected: clean
- `make test-fast` -- expected: all pass

## Review Triage Log

Quick pass: 0 high, 2 medium, 1 low (patched), 1 low rejected, 0 false.
- medium (patch): `docs/configuration.md` model checklist still asked for "one Russian meaning" -- reworded to a specific translation, no generic word, alternatives closest first.
- low (patch): GENERATE_SENTENCE eval task missed the closest-first alternatives order -- added.
- low (patch): GENERATE_VOCABULARY eval task missed exampleRussian reusing the main translation -- added.
- low (rejected): no test pins the eval task texts -- they are judge guidance, not behaviour; a test would only restate the strings.
