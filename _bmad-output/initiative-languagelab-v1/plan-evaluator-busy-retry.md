---
title: 'Evaluator: wait and retry on OpenRouter "try later" errors; count what still fails as infrastructure, not the model'
type: 'feature'
ticket: ''
created: '2026-12-04'
status: 'built'
baseline_revision: '0f8e64a63c425a52c0efb1669809a521a449a4be'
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

**Problem:** When OpenRouter refuses a request for account reasons, such as HTTP 402 `in_flight_budget_exhausted` or HTTP 429 rate limit, the case instantly scores 0 as an `llm_failed` model failure. A run with too many requests in flight therefore ranks models by the account's credit, not their quality. Real runs had 118 of 120 cases fail this way.

**Approach:**
- The evaluator's OpenRouter clients wait out "try later" refusals and retry a few times.
- A case that still can't get through is an infrastructure error. It's recorded, counted separately, and left out of the mean, never scored 0.
- The main app's behaviour is unchanged.

## Boundaries & Constraints

**Always:**
- Retry happens in `OpenRouterLlm` and only when the constructor gets `busy_retries > 0`. The evaluator passes it for candidates, the judge, generation and Ask reference; the main app passes nothing.
- **Retried:** HTTP 429, and HTTP 402 whose `error.metadata.reason` is `in_flight_budget_exhausted`.
- **How long to wait:**
  - the `Retry-After` header, or else `error.metadata.headers["Retry-After"]`, in seconds;
  - with neither, a backoff of 5 s, 10 s, 20 s … capped at 120 s;
  - any wait is capped at 300 s, plus 0–10 % jitter.
- **Retries:** default 5. `--busy-retries N` on `run`, `datasets` and `serve`, with 0 meaning no retry.
- **When retries run out,** or on any other 402 (e.g. out of credits, where waiting can't help), the adapter raises `LlmUnavailable`, a subclass of `AppError(LLM_FAILED)`, so the app's wire contract is unchanged.
- **In the runner:**
  - a candidate's `LlmUnavailable` gives `score: null, error: "infra_failed"`;
  - stats gain `infra_failures`, which old run files read as 0;
  - infra cases are excluded from means like `judge_failed`;
  - the CLI summary and the UI cells show `N infra`.
- **Judge and generation:** a judge's `LlmUnavailable` stays `judge_failed`, already excluded. Generation keeps treating it like any failed batch or golden.
- **Logs:** each wait is a WARNING with the context tag (status, reason, `retry k/N in Ns`). An infra case is a WARNING saying it is not counted against the model.
- Waiting holds the case's concurrency slot, so fewer requests are in flight while OpenRouter is saturated.

**Never:**
- No retry or new behaviour in the main app.
- No retry on other errors (5xx, timeouts, invalid output keeps its single retry).
- No change to the dataset format.
- Tests never sleep in real time; the sleep is injectable.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Busy then OK | 402 in_flight with `Retry-After: 120`, then 200 | waits 120 s (+ jitter), case scored normally | WARNING per wait |
| 429 no header | 429 ×2 then 200 | waits about 5 s then about 10 s, then scored | — |
| Huge Retry-After | `Retry-After: 3600` | waits 300 s | — |
| Retries exhausted | 429 on every attempt, `--busy-retries 2` | 3 requests, then `infra_failed`, score null, out of the mean, counted in `infra_failures` | WARNING "not counted against the model" |
| Other 402 | 402 `insufficient_credits` | no retry; `infra_failed` | — |
| Not busy | 500, 404, timeout | unchanged: `llm_failed`, score 0, no retry | — |
| Main app | 429 | unchanged: one request, `llm_failed` | — |
| Old run file | no `infra_failures` key | loads with 0 | — |
| No retry | `--busy-retries 0`, 429 | one request, `infra_failed` | — |

</frozen-after-approval>

## Code Map

- `src/language_lab/adapters/openrouter/__init__.py`:
  - `OpenRouterLlm.__init__`: add keyword `busy_retries: int = 0` and `sleep: Callable[[float], Awaitable[None]] = asyncio.sleep`.
  - `_post`: the `not response.is_success` branch (≈ line 343) is where to classify busy responses, wait and re-POST; `_error_message` already parses `error.message`/`metadata`.
  - Add `class LlmUnavailable(AppError)` with code `LLM_FAILED`, defined here.
  - The diagnostics logging from the previous change stays as is.
- `src/language_lab/domain/errors.py` -- `AppError`/`ErrorCode`: no new code (wire contract unchanged).
- `src/language_lab/evals/runner.py`:
  - `execute.one` (≈ lines 300–340): catch `LlmUnavailable` before `AppError`.
  - `_stats` (≈ line 150) and `_Stats` (≈ line 75): add `infra_failures: int = 0` and an `INFRA_FAILED` constant.
  - The mean already skips `score is None`.
- `src/language_lab/evals/{cli,generate,judge,web}.py` -- every `OpenRouterLlm(...)` built in `cli.py` gets `busy_retries=args.busy_retries`; add the `--busy-retries` flag (≥ 0) to `run`, `datasets` and `serve`. CLI summary columns ≈ lines 190–210.
- `src/language_lab/evals/static/eval.js` ≈ lines 91 and 100 -- show `· N infra`; the hint text in `index.html` explains it.
- `tests/support/evals.py` `OpenRouterStub` -- add scripted per-request statuses and headers; `tests/unit/test_openrouter_diagnostics.py` has the adapter patterns to follow.

## Tasks & Acceptance

**Execution:**
- [ ] `src/language_lab/adapters/openrouter/__init__.py` -- `busy_retries`, `sleep`, busy classification, `Retry-After` parsing and capping, `LlmUnavailable`, WARNING per wait -- retry where the response is seen
- [ ] `src/language_lab/evals/runner.py` -- `infra_failed`, `infra_failures`, excluded from the mean, logs -- fair scores
- [ ] `src/language_lab/evals/cli.py` -- `--busy-retries` (default 5) on run/datasets/serve, passed to every client; summary column -- control
- [ ] `src/language_lab/evals/static/{eval.js,index.html}` -- infra count in cells and overall, hint text -- visible in the UI
- [ ] `tests/unit/test_openrouter_busy_retry.py`, `tests/unit/test_evals_runner.py`, `tests/unit/test_evals_cli.py` -- every matrix row with a fake sleep that records the waits
- [ ] `docs/evaluator.md` -- the retry behaviour, `--busy-retries`, what "infra" means, and the tip to lower `--concurrency`

**Acceptance Criteria:**
- Given a run where OpenRouter answers 402 `in_flight_budget_exhausted` to some candidate calls, when the retries succeed, then those cases are scored normally. When they don't, the model's mean is computed only over the cases it actually answered or failed itself.
- Given the main app's suite, when it runs, then it passes unchanged.

## Review Triage Log

**Pass 1 (quick lens)** — high 0, medium 2, low 0, false 0, maybe-false 0.

| # | Finding | Verdict | Route | Evidence / action |
|---|---------|---------|-------|-------------------|
| 1 | Candidate latency includes busy-retry waits | medium | patch | `started` is taken before `op.answer`, which now contains `_post`'s sleeps. Subtract the slept time with a per-case contextvar counter |
| 2 | Ask reference can block one HTTP request for about 27 minutes with no progress shown | medium | defer | Real, but the frozen Boundaries pass `busy_retries` to Ask reference, so changing that needs the user. Logged in deferred-work.md |

## Verification

**Commands:**
- `make lint` -- clean
- `make test` -- all green except the two Python 3.15 release-wheel tests, which already fail

**Manual checks:**
- `uv run language-lab-eval run --tier quick --models qwen/qwen3.6-35b-a3b --concurrency 8`: waits appear as WARNINGs, and the summary shows any `infra` cases separately.
