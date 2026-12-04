---
title: 'Evaluator UI: browse, examine, correct and create golden datasets'
type: 'feature'
ticket: ''
created: '2026-12-04'
status: 'built'
baseline_revision: '1bb27967727c7d3528a864596ede4add701b06a9'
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

**Problem:** In `language-lab-eval serve`, the only sign of datasets is a collapsed list of the ones that exist. You can't look inside a dataset, fix a bad golden answer or input, or create one without going back to the CLI.

**Approach:** A Datasets section in the evaluator page. It shows all 36 Language × Operation × Tier slots with their state, and you can open one to read its cases, edit, add or delete them (each validated against the Operation's models), ask the reference model to re-answer an input, and generate or regenerate a slot with the reference model in the background.

## Boundaries & Constraints

**Always:**
- Edits go through the server. A case's `input` must validate as the Operation's input model, and its `golden` as its answer model. If not, the API returns 422 with the field error and nothing is saved.
- Saves are atomic (`save_dataset`) and stamp a new optional `updated` field on the Dataset; files without it still load.
- A slot can't be edited while it is being generated (409), and a slot already generating can't be started again (409).
- Generating from the UI goes through `generate_datasets`, keeping its rules: tiers share no Target, kept files and seeds are excluded, and nothing is written on failure. Regenerating replaces an existing file and asks for confirmation in the page first.
- Saved runs keep their own copies of input and golden, so editing a dataset never changes a past report.
- Every server value is set as text in the page, never as HTML. The loopback/Origin guard covers the new routes.

**Never:**
- No change to the main app or to run and judge behaviour.
- No free-text JSON written to disk without validation.
- No editing of a dataset's language, operation or tier.
- Tests never call OpenRouter.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Browse | some slots exist | 36 slots: `missing`, `ready` (case count vs the tier's size, reference, created/updated), `generating`, or `failed` with its message | Unreadable file shows as `invalid`, not a crash |
| Examine | open `en/translate/quick` | each case's id, input and golden, pretty-printed | Unknown slot or missing file → 404 |
| Correct | edit a case's golden or input, Save | file updated, `updated` stamped, the page shows the saved values | Invalid JSON or schema mismatch → 422 naming the field; file unchanged |
| Add / delete case | add with input + golden; delete with confirm | new id `c###` one past the highest; deleted case gone | Deleting the last case is refused (422): a dataset keeps ≥ 1 case |
| Re-answer | "Ask reference" on an edited input | the reference model's answer fills the golden editor; not saved until Save | Reference failure → error code shown, editor unchanged |
| Create | Generate on a missing slot | `generating`, then `ready` with its tier's size | Generation failure → `failed` with message; no file |
| Regenerate | Regenerate on a ready slot, confirm | file replaced by a fresh generation | Cancelled confirm → nothing sent |

</frozen-after-approval>

## Code Map

- `src/language_lab/evals/datasets.py` -- `Dataset` (add `updated: str | None = None`), `dataset_path`, `save_dataset` (atomic), `list_datasets` (skips invalid files today; the new slot listing must report them as `invalid`), `TIER_SIZES`.
- `src/language_lab/evals/operations.py` -- `spec(op).parse_input` / `parse_answer` validate edits; `spec(op).answer(llm, language, raw)` re-answers an input on the wire.
- `src/language_lab/evals/generate.py` -- `generate_datasets(root, [lang], [op], [tier], api_key=, reference=, force=, report=)` returns False on failure and reports `failed …` lines; reuse as is for one slot.
- `src/language_lab/evals/web.py` -- `create_eval_app` (add injected `generate` and `answer` callables so tests use fakes), the loopback guard, the existing `GET /api/datasets` (replace its body with the slot listing; the run form still reads it).
- `src/language_lab/evals/cli.py` `_serve` -- builds the factories with the key; wire `generate` → `generate_datasets(... reference=REFERENCE_MODEL)` and `answer` → `spec(op).answer(OpenRouterLlm(key, [REFERENCE_MODEL]), …)`, closing the client.
- `src/language_lab/evals/static/{index.html,eval.js,eval.css}` -- replace the `<details>` Datasets list with the new section; keep the `el()` text-only helpers. Add a separate `datasets.js` module if `eval.js` grows past ~400 lines.
- `tests/support/evals.py` (`seed_datasets`, `input_for`, `FakeJudge`, `serve_app`), `tests/api/test_evals_web.py`, `tests/e2e/test_evals_ui.py` -- extend these, and don't break the existing journey.

## Tasks & Acceptance

**Execution:**
- [x] `src/language_lab/evals/datasets.py` -- `updated` field; `DatasetSlot` listing for all 36 slots (missing/ready/invalid); case add/replace/delete helpers that validate through the Operation spec and save atomically -- one place for the rules
- [x] `src/language_lab/evals/web.py` -- `GET /api/datasets` (slots plus in-memory generating/failed state), `GET /api/datasets/{lang}/{op}/{tier}`, `PUT …/cases/{id}`, `POST …/cases`, `DELETE …/cases/{id}`, `POST …/answer` (`{input}` → golden, not saved), `POST …/generate` (`{force}`, 202, background) -- API
- [x] `src/language_lab/evals/cli.py` -- wire `generate`/`answer` in `serve` -- real reference model
- [x] `src/language_lab/evals/static/*` -- Datasets grid (rows lang/op, columns tiers, state + Open / Generate / Regenerate), dataset editor (per-case input and golden textareas, Save, Delete, Ask reference, Add case), inline 422 messages, polling while anything is generating -- UI
- [x] `tests/unit/test_evals_datasets.py`, `tests/api/test_evals_web.py`, `tests/e2e/test_evals_ui.py` -- every matrix row; one e2e journey: generate a missing slot with a fake generator, open it, fix a golden answer, reload and see it saved -- coverage
- [x] `docs/evaluator.md` -- a "Managing datasets in the UI" section -- docs

**Acceptance Criteria:**
- Given a dataset edited in the UI, when a run uses its tier, then the run's cases carry the edited input and golden answer.
- Given the existing evaluator and app suites, when `make test` runs, then they pass.

## Review Triage Log

**Pass 1 (quick lens)** — high 0, medium 3, low 3, false 0, maybe-false 0.

| # | Finding | Verdict | Route | Evidence / action |
|---|---------|---------|-------|-------------------|
| 1 | Sibling tiers of one Language × Operation can generate at once, or be edited while one generates, so their Targets overlap | medium | patch | Guard is per slot and `generate_datasets` snapshots kept files once. Guard on the (language, operation) pair |
| 2 | `failed` never clears; a failed Regenerate hides a usable file | medium | patch | Only `start_generation` pops it. Clear on a successful edit; show `cases / size` beside the failure |
| 3 | Grid polling stops after one fetch error; the stale error stays | low | patch | Trivial: reschedule, and clear the error on success |
| 4 | Delete/Add rebuild the editor and drop unsaved edits in other cases | medium | patch | `renderEditor` rebuilds every block. Touch only the affected block |
| 5 | Hand edits can repeat a Target already used in the dataset or a sibling tier | low | reject | The plan applies the uniqueness rule to generation only; a deliberate hand edit is the user's choice, and checking it adds new cross-file logic |
| 6 | Unknown slot with a malformed body gives 422, not 404 | low | reject | FastAPI validates the body first; the UI always sends well-formed bodies |

## Design Notes

A tier's size is nominal once edited: the grid shows `cases / size` (for example `9 / 10`) and runs use whatever cases the file has. Generation state lives in memory in the server: after a restart a slot is either missing or ready, never stuck as "generating".

## Verification

**Commands:**
- `make lint` -- clean
- `make test` -- all green except the two Python 3.15 release-wheel tests, which already fail before this change

**Manual checks:**
- `uv run language-lab-eval serve`: generate `en/translate/quick`, open it, fix one golden answer, reload.
