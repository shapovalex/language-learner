---
title: 'Evaluator console logs: what it does and exactly why something failed'
type: 'feature'
ticket: ''
created: '2026-12-04'
status: 'built'
baseline_revision: '99b9c687632b3d68913c5c4b892387d2cd4cd6cc'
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

**Problem:** When something fails in the evaluator, you can't tell why. Two real runs scored 118 of 120 cases `llm_failed`, with no status, upstream message or validation error anywhere, because the OpenRouter adapter deliberately drops every detail (AD-15).

**Approach:** `language-lab-eval` logs to the console (stderr):
- what each command is doing: start, scope, progress and summaries;
- for every failure, the exact reason: HTTP status and OpenRouter's error body, timeout or connection error, refusal, invalid JSON or schema mismatch with the validation error and an excerpt of the answer, judge and generation failures, unexpected exceptions with a traceback;
- with `--verbose`, the full request and response content.

The adapter emits these details only to a logger that the evaluator passes in. The main app passes none, so it stays silent as before.

## Boundaries & Constraints

**Always:**
- **Format:** every line has a time, a level and a context tag, e.g. `[run 20261204-… openai/gpt-x en/translate c003]` or `[gen fr/examples/quick]`. Concurrent lines can then be told apart, which a contextvar plus a logging Filter makes possible.
- **Levels:** INFO by default; `-v/--verbose` sets DEBUG on all subcommands.
- **Failure lines:** WARNING for one case's failure, ERROR for a run or generation that fails. Each names the model and the reason. An upstream body or answer excerpt is cut at 2,000 characters.
- **Secrets:** the API key and the `Authorization` header are never logged.
- **`serve`:** logs each API request (method, path, status, ms) and the start and end of background runs and generations. Uvicorn's own output stays at warning.

**Never:**
- The main app logs nothing new: no OpenRouter detail and no content.
- `OpenRouterLlm` without a diagnostics logger behaves and logs exactly as today.
- No log files or rotation; console only.
- No change to scoring, retries or the run and dataset file formats. Decision: failure reasons go to the console only, never into run files or the UI.

**Also:** add `evals/runs/` to `.gitignore` (decision: run results stay local, datasets stay committable).

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Start a run | `run --tier quick --models a,b` | INFO: scope, models, judge, case count; one INFO per finished case (score, latency); a summary table at the end | — |
| HTTP error | OpenRouter 404 `{"error":{"message":"No endpoints found that support response_format"}}` | WARNING with the context tag, model, `HTTP 404` and that message | Case still `llm_failed`, score 0 |
| Timeout / no connection | httpx timeout | WARNING naming the exception type and timeout | same |
| Invalid output | answer fails the schema twice | WARNING per attempt with the pydantic error (field paths) and an excerpt of the content; then `llm_invalid_output` | same |
| Refusal | content null / `refusal` set | WARNING "refused" with the refusal text when given | same |
| Judge failure | judge call fails | WARNING tagged as judge with the reason | `judge_failed` as today |
| Generation | `datasets` / UI Generate | INFO per round: inputs asked, received, duplicates dropped, goldens failed; ERROR with the reason when the slot fails | — |
| Unexpected exception | a bug in runner, generator or a route | ERROR with traceback | Run marked failed as today |
| Verbose | `-v` | DEBUG: request body (system and user prompt, schema name, models), response content, provider and model that answered, token usage | Key never shown |
| Main app | normal use | no new log lines | — |

</frozen-after-approval>

## Code Map

- `src/language_lab/adapters/openrouter/__init__.py` -- `OpenRouterLlm.__init__` gains keyword `diagnostics: logging.Logger | None = None`. `_post` raises `LLM_FAILED` from `httpx.HTTPError`/`ValueError`/a non-2xx status: with diagnostics, log the status, body excerpt (`error.message` when JSON) or exception type before raising. `_validate` raises `_InvalidOutput`: log the reason, the pydantic errors and a content excerpt per attempt. DEBUG logs the body without headers. Nothing logged when `diagnostics` is None.
- `src/language_lab/app.py` `_configure_logging` -- configures logger `language_lab` at INFO for the main app; do not touch. The evaluator's logger must not be `language_lab.*`, or the main app's handler config could matter. Use `language_lab_eval`.
- `src/language_lab/evals/` -- new `log.py` (`configure(verbose)`, the contextvar `context(tag)` context manager, the filter, `excerpt()`). Then use it in:
  - `runner.py` `execute.one`: tag, per-case INFO and WARNING, `logger.exception` in the broad excepts;
  - `generate.py` `_Generator`: round stats, failed batch and golden reasons;
  - `judge.py`: through the adapter's diagnostics;
  - `web.py`: request-log middleware, background start and end, exceptions in `go()`;
  - `cli.py`: `-v/--verbose` on every subcommand, `configure()` in `main`, and diagnostics passed to every `OpenRouterLlm` it builds.
- `src/language_lab/evals/datasets.py`, `operations.py` -- unchanged.
- `tests/support/evals.py` `OpenRouterStub` -- can already return error statuses or bad bodies; extend it to return a 404 with an OpenRouter error body and a refusal.

## Tasks & Acceptance

**Execution:**
- [x] `src/language_lab/adapters/openrouter/__init__.py` -- optional diagnostics logger; failure-reason and DEBUG traffic logging -- the exact why lives where the failure happens
- [x] `src/language_lab/evals/log.py` -- console handler on stderr, format `%(asctime)s %(levelname)s [%(context)s] %(message)s`, context filter, `excerpt(text, 2000)` -- one setup
- [x] `src/language_lab/evals/{runner,generate,web,cli}.py` -- context tags, INFO progress, WARNING/ERROR with reasons, tracebacks for unexpected exceptions, `--verbose` -- coverage of every command
- [x] `tests/unit/test_openrouter_diagnostics.py`, `tests/unit/test_evals_logging.py`, `tests/api/test_evals_web.py` -- every matrix row via `caplog`; with no diagnostics logger the adapter emits nothing (assert no records); the key never appears in any record, even at DEBUG
- [x] `.gitignore` -- add `evals/runs/` -- decided with the user
- [x] `docs/evaluator.md` -- a "Logs" section: what INFO shows, what `--verbose` adds, reading a failure line

**Acceptance Criteria:**
- Given a model OpenRouter can't serve with structured outputs, when `run` uses it, then the console shows, per failed case, a line naming that model and OpenRouter's own error message.
- Given the main app's suite, when it runs, then it passes unchanged, and the adapter tests confirm no records without diagnostics.

## Review Triage Log

**Pass 1 (quick lens)** — high 0, medium 1, low 5, false 0, maybe-false 0.

| # | Finding | Verdict | Route | Evidence / action |
|---|---------|---------|-------|-------------------|
| 1 | `datasets` CLI: an unexpected exception gets a raw traceback with no tagged ERROR line | medium | patch | `_batch`, `_golden` and `tiers_of` catch only `AppError`/`GenerationFailed`, and there's no `logger.exception` on the CLI path. Log under the `[gen …]` tag |
| 2 | Docs say content is logged only with `--verbose`, but failure lines quote excerpts | low | patch | Trivial doc correction |
| 3 | Docs say "the line before it says why", which isn't true under concurrency | low | patch | Trivial doc correction: lines pair up by tag |
| 4 | OpenRouter's `error.message` isn't cut at 2,000 characters | low | patch | `_error_message` doesn't call `_excerpt` |
| 5 | The round's "duplicates" count also counts over-count and empty inputs | low | patch | Reword the line |
| 6 | The timeout line claims "after 60s" | low | patch | Reword it to state the limit |

## Verification

**Commands:**
- `make lint` -- clean
- `make test` -- all green except the two Python 3.15 release-wheel tests, which already fail

**Manual checks:**
- `uv run language-lab-eval run --tier quick --models <a model that failed before> --language fr --operation translate`: each failure line shows why.
