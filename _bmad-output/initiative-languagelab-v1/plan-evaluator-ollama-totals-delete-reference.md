---
title: 'Evaluator: Ollama models, run totals for comparison, delete datasets, pick the reference model'
type: 'feature'
ticket: ''
created: '2026-12-04'
status: 'built'
baseline_revision: 'd863f1d9f05a7d8215e73741cc1ecc0820e6ab64'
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

**Problem:** The evaluator can only call OpenRouter, so local Ollama models can't be compared with hosted ones. A run's report shows only a mean per model, which makes runs hard to compare. A golden dataset can't be deleted from the UI. The UI always generates and re-answers datasets with `openai/gpt-6-luna`.

**Approach:** (1) A model id `ollama/<name>` (for example `ollama/qwen3:8b`) routes to a local Ollama server through its OpenAI-compatible endpoint. It works anywhere a model id goes: candidate, judge, or reference. (2) Each model gets aggregate fields: total score, the maximum possible total, and latency. These are shown in the report and the runs list. (3) A Delete action for a dataset slot. (4) A reference-model field in the Datasets section, used by Generate, Regenerate and Ask reference.

## Boundaries & Constraints

**Always:**
- Ollama requests use the same prompts, strict JSON Schemas, validation and single invalid-output retry as OpenRouter. The body is `{model, messages, response_format: json_schema, stream: false}` sent to `{ollama_url}/v1/chat/completions` with no key, with a longer timeout than OpenRouter's (local models are slow).
- The Ollama URL comes from `--ollama-url`, or else `OLLAMA_HOST`, or else `http://localhost:11434`.
- The model picker lists OpenRouter's models plus Ollama's installed ones (`GET /api/tags`, as `ollama/<name>`). When Ollama can't be reached, only OpenRouter's are listed, and the reverse also holds.
- `OPENROUTER_API_KEY` is required only when an OpenRouter model is used. A run or generation that uses only Ollama models works without it. `serve` starts without the key and logs a warning, and an OpenRouter call made without the key fails with a clear message.
- Dataset files already record `reference`, and the grid shows it.
- Deleting a dataset needs a confirmation in the page. It gives 409 while any tier of that Language × Operation is generating, and 404 when there's no file. Past runs keep their own copies.
- Old run files load and show the new aggregates: a done run's summary is recomputed from its results when loaded.
- Every value from the server is set as text. The loopback/Origin guard covers the new routes.

- Decisions: Ollama is for the evaluator only. Aggregates appear in the report and the runs list, with no cross-run comparison view.

**Never:** No change to the main app's behaviour. The OpenRouter request body and headers stay byte-identical, and the `OpenRouterLlm` refactor is internal only. No new runtime dependencies. Tests never call OpenRouter or Ollama.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Ollama candidate | `run --models ollama/qwen3:8b,openai/x` | both scored, ranked together | Ollama down → that model's cases `llm_failed`, scored 0, reason logged |
| Ollama only, no key | `run --models ollama/a --judge ollama/b` | run completes | — |
| OpenRouter, no key | `run --models openai/x`, empty key | exit 1 naming the key | — |
| Totals | done run | per model and cell: `total`, `max_total` (5 × scored), mean latency ms; runs list shows each model's rank, mean and total | — |
| Delete dataset | Delete on a ready slot, confirm | file removed, slot `missing` | generating → 409; missing → 404; cancel → nothing sent |
| Other reference | reference `ollama/qwen3:8b`, Generate | dataset written with `reference: ollama/qwen3:8b` | failure → slot `failed`, no file |

</frozen-after-approval>

## Code Map

- `src/language_lab/adapters/openrouter/__init__.py` -- `OpenRouterLlm.complete` builds the body inline and `_send` posts to `CHAT_COMPLETIONS`. Add overridable `_body(messages, name, schema)` and `_url` hooks plus a `timeout` constructor kwarg (default `TIMEOUT_S`, and the timeout log message uses it). Behaviour for the app stays identical; `tests/unit` for the adapter must pass unchanged.
- `src/language_lab/evals/ollama.py` (new) -- `OllamaLlm(OpenRouterLlm)`: `_url` = `{base}/v1/chat/completions`, `_body` = single `model`, no `provider`, `stream: false`, no Authorization header. `OLLAMA_PREFIX = "ollama/"`, `ollama_url(flag)`, `fetch_ollama_models(url, transport)` → `list[ModelInfo]` from `/api/tags`.
- `src/language_lab/evals/cli.py` -- `_llm(key, model, …)` becomes a factory that dispatches on the prefix. `api_key()` must not exit when every model in use is `ollama/` (make the key lazy: `""` allowed, failing at first OpenRouter use with a clear message). `models` and `serve` merge both lists. `serve` passes `generate`/`answer` a `reference` argument. Add `--ollama-url` to the commands that call models.
- `src/language_lab/evals/generate.py` -- `generate_datasets(api_key=…)` builds `OpenRouterLlm` itself. Change it to take an `llm` factory (or a prebuilt llm) so the reference can be Ollama, and keep `reference` as the recorded name.
- `src/language_lab/evals/judge.py` -- `OpenRouterJudge` takes any `OpenRouterLlm` (Ollama is a subclass), so no change beyond the type hint.
- `src/language_lab/evals/runner.py` -- `_Stats` adds `total: int = 0`, `max_total: int = 0`, `latency_ms_mean: float | None = None` (defaults keep old files valid; `extra="forbid"` stays). `RunInfo` adds `leaderboard: list[...] = []` (model, rank, mean, total, max_total). `load_run` and `list_runs` re-`summarize` DONE runs.
- `src/language_lab/evals/datasets.py` -- add `delete_dataset(root, lang, op, tier)` (raises `DatasetMissing`).
- `src/language_lab/evals/web.py` -- `DELETE /api/datasets/{lang}/{op}/{tier}` (uses `editable`; clears `failed`). `GenerateBody` and `AnswerBody` gain `reference: str = REFERENCE_MODEL` (non-blank). The `DatasetGenerator`/`Answerer` types gain the reference. `/api/models` merges both listers (the cache is filled only on success).
- `src/language_lab/evals/static/{index.html,datasets.js,eval.js,eval.css}` -- reference input (datalist shared with the model picker) in Datasets. Delete button per ready/invalid slot with `confirm`. Summary cells show `mean · total/max · ms`. Runs table gets a "Scores" column (`#1 model 4.20 (42/50)`). Judge input uses the same datalist.
- `tests/support/evals.py` -- `OpenRouterStub`, `FakeGenerator`, `FakeAnswerer`, `FakeJudge`, `serve_app`. Extend the fakes to record the reference, and add an Ollama stub transport.
- `docs/evaluator.md` -- document Ollama, totals, delete and reference.

## Tasks & Acceptance

**Execution:**
- [x] `src/language_lab/adapters/openrouter/__init__.py` -- `_body`/`_url` hooks, `timeout` kwarg -- reuse the request path
- [x] `src/language_lab/evals/ollama.py` -- `OllamaLlm`, URL resolution, `/api/tags` lister -- Ollama provider
- [x] `src/language_lab/evals/cli.py`, `generate.py` -- prefix-dispatching llm factory, lazy key, `--ollama-url`, reference through `serve` -- wiring
- [x] `src/language_lab/evals/runner.py` -- totals, latency, leaderboard, re-summarize on load -- aggregates
- [x] `src/language_lab/evals/datasets.py`, `web.py` -- delete route, reference in generate/answer bodies, merged model list -- API
- [x] `src/language_lab/evals/static/*` -- reference field, Delete, totals in the report and the runs list -- UI
- [x] `tests/unit/test_evals_ollama.py`, `test_evals_runner.py`, `test_evals_cli.py`, `test_evals_datasets.py`, `tests/api/test_evals_web.py`, `tests/e2e/test_evals_ui.py` -- every matrix row; e2e: delete a slot, and generate with a non-default reference -- coverage
- [x] `docs/evaluator.md` -- sections for Ollama, comparing runs, deleting datasets, choosing the reference -- docs

**Acceptance Criteria:**
- Given an old run file without the new fields, when it is opened in the UI, then it shows totals and latency.
- Given the main app's test suite, when `make test` runs, then it passes unchanged.

## Review Triage Log

**Pass 1 (quick lens)** — high 0, medium 1, low 4, false 0, maybe-false 0.

| # | Finding | Verdict | Route | Evidence / action |
|---|---------|---------|-------|-------------------|
| 1 | `serve` without a key: the warning says "until it is set", but the key is read once; after it's added to `.env`, `_KeylessLlm` re-reads the config and logs "not set" | medium | patch | `_llm` calls `_read_key()[1]`, which returns `""` once the key exists. Word the warning as "set it and restart", and give a fixed reason |
| 2 | A keyless OpenRouter candidate under `serve` also logs "OpenRouter refused the call", and the run ends done with every case infra | low | reject | The plan's clear message is logged (`not called: …`). Infra is accurate, since the model never saw the call. A 422 at run start would add a new parameter and branch for a rare misconfiguration |
| 3 | `ollama_url` turns `OLLAMA_HOST=:11434` into `http://:11434` | low | patch | Direct correction: fill in `127.0.0.1` for an empty host |
| 4 | The `models` subcommand's help still names only OpenRouter | low | patch | Direct text fix |
| 5 | The docs say Delete appears on failed slots; the UI shows it only when a file exists | low | patch | Correct the docs to match the UI and the plan |

## Design Notes

`max_total` is 5 × scored cases, so `total / max_total` compares models fairly even when infra or judge failures differ. Latency mean covers cases where the candidate answered or failed, but excludes infra failures. Ollama latency includes queueing inside Ollama when the concurrency is above its `OLLAMA_NUM_PARALLEL`, so the docs advise `--concurrency 1`–`2` for local models.

## Verification

**Commands:**
- `make lint` -- clean
- `make test` -- all green (except the two pre-existing Python 3.15 release-wheel failures, if still present)

**Manual checks:**
- With Ollama running: `uv run language-lab-eval run --tier quick --models ollama/<installed> --language en --operation translate --judge ollama/<installed>`. Then `serve`: delete a slot, generate it with an Ollama reference, and see totals in the runs list.
