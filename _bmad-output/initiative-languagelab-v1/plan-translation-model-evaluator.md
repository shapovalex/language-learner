---
title: 'Model evaluator: golden datasets by gpt-6-luna, OpenRouter candidates, luna as judge, CLI + UI'
type: 'feature'
ticket: ''
created: '2026-12-04'
status: 'built'
baseline_revision: 'b1fce34f57606ad593d8d256977a087f5c86d5b4'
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

**Problem:** The only way to judge a new OpenRouter model for LanguageLab's LLM work is the manual five-row check in `docs/configuration.md`, so trying more models is slow and the results can't be compared.

**Approach:** A separate `language-lab-eval` command with its own web UI. It (1) generates golden datasets with `openai/gpt-6-luna`: quick (10 cases), medium (30) and comprehensive (100) for each Language × Operation; (2) runs candidate OpenRouter models on a dataset through the app's real prompts, and has luna grade each answer against the golden one; (3) saves and shows comparable reports. Hugging Face local models are deferred (deferred-work.md).

## Boundaries & Constraints

**Always:** Candidates are called through `OpenRouterLlm` with that one model alone (no fallback list), so the eval measures the production prompts and schemas. Operations: `generate_vocabulary`, `generate_sentence`, `check_grammar`, `examples`, `example_choices`, `translate`; Languages: `en`, `fr`. Reference and judge default to `openai/gpt-6-luna`, overridable by flag. The key comes from `OPENROUTER_API_KEY` through `load_settings()`. Data lives under a `--dir` (default `./evals`): `datasets/{lang}/{operation}/{tier}.json`, `runs/{run_id}.json`. A candidate's failed or invalid answer scores 0 with its error code and is never sent to the judge. Concurrency is capped (default 8 in flight). Decision: the three tiers are independent datasets, each generated separately (no shared or sliced cases).

**Never:** No change to the main app's routes, UI, settings or behaviour beyond a public `complete()` on `OpenRouterLlm`. No new runtime dependencies. No Hugging Face. Never logs prompts or answers (AD-15); content only goes to the run files. Tests never call OpenRouter.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Generate datasets | `language-lab-eval datasets --language fr --operation translate` | 3 files written for fr/translate; each case has `input` and `golden` | Existing file kept unless `--force` |
| Run | `run --tier quick --models a/x,b/y` | One run file: per case per model the answer, score 1–5, rationale, latency; summary per model × lang × op | Missing dataset → exit 1 naming it |
| Candidate fails | model returns invalid JSON twice | case score 0, `error: llm_invalid_output`; run continues | — |
| Judge fails | judge call errors | case `score: null`, `error: judge_failed`; excluded from means, counted | — |
| No key | empty `OPENROUTER_API_KEY` | exit 1 with message | — |
| UI | `serve`, pick tier/models/scope, Start | run appears with live progress; finished run shows a model × (lang, op) table of mean scores and failures; a cell drills into cases | Unknown run id → 404 |

</frozen-after-approval>

## Code Map

- `src/language_lab/adapters/openrouter/__init__.py` -- `OpenRouterLlm`; rename `_complete` to public `complete` (keep callers) so eval can send its own prompts/schemas. Reuse `strict_json_schema`/`strict_schema` for new schemas.
- `src/language_lab/ports/llm.py` -- the 5 methods the operations map to (`generate` covers vocabulary and sentence via `Category`).
- `src/language_lab/domain/helpers.py`, `domain/items.py` -- answer models + `generated_model(category)`; golden answers are their `model_dump(by_alias=True)`.
- `src/language_lab/settings.py` -- `load_settings()` for the key; do not add keys.
- `src/language_lab/app.py` -- pattern only (FastAPI app factory, `StaticFiles`, `main`); do not edit.
- `docs/configuration.md` "Evaluating a model" -- its five rows are good seed examples for the input-generation prompt; `tests/unit/test_docs_model_evaluation.py` checks this section, so keep it unchanged and add a pointer only if that test allows.
- OpenRouter `GET /api/v1/models` (public) -- candidate picker; keep models whose `supported_parameters` include `structured_outputs`.
- `tests/fakes/llm.py`, `tests/support/` -- reuse for tests; inject an `httpx.MockTransport` into `OpenRouterLlm`.

## Tasks & Acceptance

**Execution:**
- [x] `src/language_lab/adapters/openrouter/__init__.py` -- public `complete()` -- eval reuse
- [x] `src/language_lab/evals/datasets.py` -- `Operation`, `Tier` (quick 10, medium 30, comprehensive 100), `Case`/`Dataset` models, path layout, load/save -- data contract
- [x] `src/language_lab/evals/operations.py` -- per Operation: input model + strict schema, how to call the `Llm` port, the task text the judge sees -- one table drives generation, run and judging
- [x] `src/language_lab/evals/generate.py` -- luna writes varied inputs in batches of 25 (deduped by target; grammar about half wrong; polysemy, idioms, register, contexts), then golden answers via `OpenRouterLlm([reference])` -- datasets
- [x] `src/language_lab/evals/judge.py` + `runner.py` -- reference-guided 1–5 rubric with a short rationale; bounded concurrency; progress callback; `Run` model with per-case results and summary; save/list/load runs -- evaluation
- [x] `src/language_lab/evals/web.py` + `evals/static/{index.html,eval.js,eval.css}` -- FastAPI: `GET /api/datasets`, `GET /api/models`, `POST /api/runs` (background task), `GET /api/runs`, `GET /api/runs/{id}`; one page: start form, runs list, results table with drill-down -- UI
- [x] `src/language_lab/evals/cli.py`, `pyproject.toml` -- `language-lab-eval {datasets,run,runs,models,serve}` (serve on 127.0.0.1:8788) -- entry point
- [x] `tests/unit/test_evals_*.py`, `tests/api/test_evals_web.py`, `tests/e2e/test_evals_ui.py` -- matrix rows, tier sizes, scoring/summary math, API, one UI journey with a fake runner
- [x] `docs/evaluator.md`, `README.md` link -- how to generate datasets, run, serve, read the report, cost note

**Acceptance Criteria:**
- Given generated datasets, when `run --tier quick` runs two models, then the summary ranks both per Language × Operation and overall, and the run file reloads identically in the UI.
- Given the main app, when its test suite runs, then everything passes unchanged.

## Review Triage Log

**Pass 1 (quick lens)** — high 0, medium 3, low 5, false 0, maybe-false 0.

| # | Finding | Verdict | Route | Evidence / action |
|---|---------|---------|-------|-------------------|
| 1 | web `RunRequest` languages/operations not de-duplicated → cases run and billed twice | medium | patch | Reproduced by the reviewer (total=4 on a 2-case dataset); de-duplicate in validators |
| 2 | Concurrency cap is per run, not per `serve` process | low | reject | Only when several UI runs are started at once; the fix adds a shared-semaphore parameter |
| 3 | `--concurrency 0` hangs forever, a negative value gives a traceback | low | patch | `Semaphore(0)` never releases; argparse type requires ≥ 1 |
| 4 | One invalid run or dataset file 500s the listing and crashes `runs` | medium | patch | Reproduced with `{}`; skip unreadable files |
| 5 | A candidate factory that raises leaves the run "running" | low | reject | `OpenRouterLlm.__init__` does no I/O and doesn't raise in practice; reads already show it as interrupted |
| 6 | Tiers of one Language × Operation can share Targets, against the "no shared cases" decision | medium | patch | Separate `seen` per tier, generated concurrently; the test only passed because of the stub's global counter. Generate tiers in sequence with shared `seen`, seeded from kept files |
| 7 | Seed example Targets aren't excluded | low | patch | Trivial: add the seeds to `seen`/`used` |
| 8 | A dataset input that fails validation is blamed on the candidate | low | reject | Needs a hand-edited dataset, since generated inputs are validated; the fix adds a new error branch |

## Design Notes

Score = luna's 1–5 against the golden answer and the operation's task text (5 = as good as or better than golden, 3 = usable with flaws, 1 = wrong); failures 0. Model mean = mean over scored cases, failures included as 0, with failure count shown separately. Latency is wall time per call.

## Verification

**Commands:**
- `make lint` -- clean
- `make test` -- all green

**Manual checks:**
- `uv run language-lab-eval datasets --language en --operation translate` then `run --tier quick --models <two ids>` then `serve`: report readable in the browser (real key, small cost).
