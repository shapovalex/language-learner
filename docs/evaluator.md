# Model evaluator

`language-lab-eval` compares OpenRouter models, and local Ollama models, on the app's own LLM
work, so you can choose what goes in `OPENROUTER_MODELS` from numbers instead of a handful of
manual Drafts. It is a separate command with its own web page; it never changes the app, its
settings or Anki.

It works in three steps:

1. **Datasets.** A reference model (`openai/gpt-6-luna` by default) writes varied inputs for each
   Language × Operation, then answers each one through the app's real prompts and schemas. That
   answer is the golden one.
2. **Runs.** Each candidate model answers every case of a dataset tier through the same prompts
   and schemas, alone (no fallback list). A judge model (`openai/gpt-6-luna` by default) grades
   each answer from 1 to 5 against the golden one.
3. **Reports.** Each run is saved as one file, shown as a table of mean scores per model and per
   Language × Operation, with every case one click away.

Operations: `generate_vocabulary`, `generate_sentence` (Generate Draft), `check_grammar`,
`examples` (CEFR example sentences), `example_choices` (an Item's ten example choices),
`translate`. Languages: `en`, `fr`.

## Before you start

The evaluator reads `OPENROUTER_API_KEY` from the app's configuration, the same `.env` the app
uses (see [Configuration](configuration.md)). When that file doesn't exist, as in a clone without
`LANGUAGE_LAB_DEV`, it reads the dev `./.env` in the working directory instead. The key is
needed only for OpenRouter models: `run` and `datasets` exit with a message naming it when one
of their models is an OpenRouter model and there is no key, and work without it when every model
is an [Ollama model](#local-models-with-ollama). `serve` starts without the key and logs a
warning; an OpenRouter call it makes then fails, and the console says why. Run it from a
clone with `uv run language-lab-eval`, or from the release wheel with `uvx --from <wheel URL>`
as in [Install](install.md), naming `language-lab-eval` instead of `language-lab`.

Everything is written under a data directory, `./evals` by default (`--dir` to change it):

| Path | What it holds |
| --- | --- |
| `datasets/{lang}/{operation}/{tier}.json` | One golden dataset: each case's `input` and `golden` answer. |
| `runs/{run_id}.json` | One run: every case's answer, score, rationale, error and latency, and the summary. |

## Generate datasets

```sh
uv run language-lab-eval datasets --language en --operation translate
```

This writes the three tiers of that Language × Operation: `quick` (10 cases), `medium` (30) and
`comprehensive` (100). The tiers are independent datasets, each generated on its own. Leave out
`--language`, `--operation` or `--tier` for all of them; each flag can be repeated. An existing
dataset is kept unless you pass `--force`. `--reference` picks another reference model.

The inputs vary on purpose: polysemous words with a context that picks the meaning, idioms,
register, false friends, and for `check_grammar` about half carry a learner's mistake. Read a
dataset before trusting it: the golden answers are only as good as the reference model.

## Local models with Ollama

A model id `ollama/<name>`, for example `ollama/qwen3:8b`, is a model installed in a local
[Ollama](https://ollama.com). It works anywhere a model id goes: a candidate, the judge, or the
reference model of a dataset.

```sh
ollama pull qwen3:8b
uv run language-lab-eval run --tier quick --models ollama/qwen3:8b,google/gemini-3.5-flash-lite \
  --language en --operation translate --concurrency 2
```

The evaluator sends an Ollama model the same prompts and strict JSON Schemas as an OpenRouter
one, through Ollama's OpenAI-compatible endpoint (`/v1/chat/completions`), with the same
validation and the same single retry on invalid output, and no key. A local model is slow, so a
request may take up to 600 s per phase before it times out (OpenRouter's limit is 60 s). If
Ollama isn't running, or doesn't have the model, each of its cases fails (`llm_failed`, scored 0)
and the console says why.

The server is `--ollama-url` (on `run`, `datasets`, `models` and `serve`), else the
`OLLAMA_HOST` environment variable, else `http://localhost:11434`. `models` and the web page's
model picker list OpenRouter's models and then Ollama's installed ones (`GET /api/tags`) as
`ollama/<name>`; when either can't be reached, the other's are listed alone.

Ollama answers only as many requests at once as its `OLLAMA_NUM_PARALLEL`; the rest queue inside
Ollama, and that wait counts in the model's latency. Use `--concurrency 1` or `2` for a run of
local models, so their latency is comparable.

## Run candidate models

```sh
uv run language-lab-eval models --search gemini
uv run language-lab-eval run --tier quick --models google/gemini-3.5-flash-lite,openai/gpt-5.6-luna
```

`models` lists OpenRouter's models that support structured outputs (strict JSON Schema), the only
ones the app can use, then the installed Ollama models. `run` evaluates the comma-separated `--models` on every dataset of the tier
(narrow it with `--language` and `--operation`), then prints the summary and the run file's path.
A missing dataset stops it before any call, naming the file. `--judge` picks another judge, and
`--concurrency` the number of cases in flight (8 by default).

### When OpenRouter says "try later"

OpenRouter refuses requests for account reasons: HTTP 429 (rate limited) or HTTP 402
`in_flight_budget_exhausted` (too many requests in flight for the account's credit). The
evaluator waits these out and sends the request again, up to `--busy-retries` times (5 by
default, on `run`, `datasets` and `serve`; `0` never retries). It waits the `Retry-After` OpenRouter
gives, or else 5 s, 10 s, 20 s … up to 120 s, never more than 300 s, plus up to 10 % jitter. Each
wait is a WARNING line such as `busy: HTTP 402 in_flight_budget_exhausted: retry 1/5 in 125s`. A
waiting case keeps its concurrency slot, so fewer requests are in flight while OpenRouter is
saturated. Other failures (5xx, timeouts, 404) are never retried this way.

A candidate call still refused after the retries, or refused with any other 402 such as running
out of credits, is `infra_failed`: the model never saw it, so it is not scored, left out of the
mean and counted in the **infra** column, not against the model. Many infra cases mean the run
asked too much at once: lower `--concurrency` (for example to 2) or add credit, then run again.
A judge call refused this way is `judge_failed`; a refused golden-answer call during `datasets`
fails like any other.

`uv run language-lab-eval runs` lists saved runs.

## Use the web page

```sh
uv run language-lab-eval serve
```

Open <http://127.0.0.1:8788/>. Pick a tier, add models (the field suggests OpenRouter's
structured-output models), choose languages and operations, and press Start. The run appears
with its progress; when it is done the report shows a table of models × (language, operation).
Pick a cell to see its cases: the input, the golden answer, the model's answer, the score, the
judge's rationale and the latency. The page only answers on loopback.

## Managing datasets in the UI

The page's **Datasets** section shows all 36 datasets, one row per Language × Operation and one
column per tier. Each shows its state:

- **missing**: no file yet. **Generate** writes it with the reference model in the background,
  following the same rules as `language-lab-eval datasets` (no Target shared with the other
  tiers, nothing written if it fails). The cell shows `generating…` until it is done.
- **ready**: `cases / size`, for example `9 / 10`, with the reference model and when it was
  created and last edited. A tier's size is nominal once you edit it: a run uses whatever cases
  the file has. **Regenerate** replaces the file with a fresh generation, after you confirm.
- **failed**: the last generation failed, with its message; no file was written.
- **invalid**: the file exists but isn't a readable dataset. Regenerate or delete it.

### Choosing the reference model

The **Reference model** field above the grid (`openai/gpt-6-luna` by default) is the model that
Generate, Regenerate and Ask reference call. Its suggestions are the same as the model picker's,
and any model id works, `ollama/<name>` included. A generated dataset records the model that
wrote it, and the grid shows it under the slot's state. The field isn't remembered: after a
reload it is the default again. `language-lab-eval datasets --reference <model>` does the same
on the command line.

### Deleting a dataset

**Delete** is on every slot that has a file: ready, invalid, or failed with the previous file
kept. It removes the file after you confirm, and the slot is **missing** again. It can't be done while any tier of that Language × Operation is being
generated. Past runs keep their own copies of the cases, so their reports don't change.

**Open** shows a dataset's cases, each with its input and golden answer as JSON you can edit:

- **Save** checks the input against the Operation's input and the golden answer against the
  app's answer schema. If either is wrong the field is named under the case and nothing is
  saved. A saved edit stamps the dataset's `updated` time.
- **Ask reference** sends the case's (edited) input to the reference model and puts its answer
  in the golden field. Nothing is saved until you press Save. A failure shows its error code.
- **Delete** removes a case after you confirm. A dataset keeps at least one case.
- **Add a case** at the end appends a case with the next `c###` id.

A dataset can't be edited while it is being generated. Saved runs keep their own copies of each
case's input and golden answer, so editing a dataset never changes a past report; the next run
of that tier uses the edited cases. Generate, Regenerate and Ask reference are paid OpenRouter
calls, unless the reference model is an Ollama one.

## Logs

Every command logs to the console (stderr) what it is doing and exactly why something failed.
Stdout keeps the results (the summary table, `wrote …` lines), so you can redirect it on its own.
Nothing is written to a log file, and failure reasons never go into run files or the page.

Each line has a time, a level and a tag in brackets saying what it is about:

```text
2026-12-04 10:12:03,481 INFO [run 20261204-101200-3fa9c1] starting: tier quick, models acme/alpha, judge openai/gpt-6-luna, languages fr, operations translate, 10 cases
2026-12-04 10:12:04,902 WARNING [run 20261204-101200-3fa9c1 acme/alpha fr/translate c003] acme/alpha: failed: HTTP 404: No endpoints found that support the provided 'response_format' parameter
2026-12-04 10:12:04,903 WARNING [run 20261204-101200-3fa9c1 acme/alpha fr/translate c003] [3/10] acme/alpha: failed: llm_failed, score 0 (1421.3 ms)
```

- **Tags.** `[run <id> <model> <language>/<operation> <case>]` for a candidate's case,
  `[run <id> judge <judge model> …]` for its grading, `[gen <language>/<operation>/<tier>]` for
  dataset generation, `[ask …]` for Ask reference and `[api]` for the web page's requests. Cases
  run concurrently; the tag tells their lines apart.
- **INFO** (the default) shows a run's scope, one line per finished case with its score and
  latency, and each model's mean at the end; each generation round's counts (inputs asked and
  received, duplicates dropped, goldens failed); and under `serve`, each API request with its
  status and time and the start and end of background runs and generations.
- **WARNING** is one case's failure, and a line with the same tag says why (cases run
  concurrently, so match lines by their tag, not by order): the model, then the HTTP
  status and OpenRouter's own error message, the timeout or connection error, the refusal, or
  for invalid output the JSON or schema error (with the field's path) and the start of the
  answer, once per attempt. A judge failure is tagged `judge`. Quoted text is cut at 2,000
  characters.
- **ERROR** is a run or a dataset that failed, with the reason; an unexpected exception comes
  with its traceback.

`-v` / `--verbose`, on any command, adds DEBUG lines: each request's system and user prompt,
schema name and model, and each answer with the provider and model that served it and the token
usage. The API key and the `Authorization` header are never logged.

## Read a report

- **Score.** 5: as good as or better than the golden answer. 4: correct, with a minor weakness.
  3: usable with clear flaws. 2: mostly wrong. 1: wrong.
- **fail.** The candidate failed: no answer (`llm_failed`) or an answer that broke the schema
  twice (`llm_invalid_output`). It scores 0 and is never sent to the judge.
- **judge.** The judge could not grade the answer (`judge_failed`). Not scored, left out of the
  mean, and counted here.
- **infra.** OpenRouter refused the candidate call for account reasons (rate limit, in-flight
  budget, credits) even after waiting (`infra_failed`). Not scored, left out of the mean, and
  counted here, not against the model. Older run files show 0.
- **Mean.** Over a model's scored cases, failures included as 0. `#1` is the best mean in its
  column; equal means share a rank.
- **Total.** `42/50`: the sum of the scored cases' scores, out of the most they could score (5 ×
  scored cases). Failures count 0; judge and infra failures are left out of both numbers.
- **Latency.** Wall time of the candidate's call, in milliseconds, less any time spent waiting out
  OpenRouter's "try later" refusals. A report cell shows the mean over every case but infra
  failures; each case shows its own.

Each report cell reads `#1 4.20 · 42/50 · 830 ms · 0 fail · 0 judge · 0 infra`: rank, mean,
total, mean latency, then the failure counts.

### Comparing runs

The **Runs** list has a **Scores** column: each model of a finished run, best first, as
`#1 acme/alpha 4.20 (42/50)`. Runs of the same tier and scope use the same datasets, so their
means and totals compare directly; `total / max_total` stays fair even when the runs had
different numbers of judge or infra failures. Run files saved before totals existed show them
too: a finished run's summary is recomputed from its cases whenever it is opened.

A model worth adding has a mean close to the reference's in every column you care about and no
failures. Before putting it in `OPENROUTER_MODELS`, still go through
[Evaluating a model](configuration.md#evaluating-a-model) in the app.

## Cost

Every call to an OpenRouter model is a paid request; an Ollama model costs only local time. Generating all datasets makes about 1,700 reference-model
answers plus their input batches; `examples` answers are the longest (30 sentences each). A run
makes one candidate call per case and model (two when the first answer is invalid) and one judge
call per answered case: 120 cases per model for the whole `quick` tier, 1,200 for
`comprehensive`. Start with `quick` and a narrow scope, and check OpenRouter's prices for the
reference and judge models. Full prompts and answers are logged only with `--verbose`; otherwise
they are only in the files under the data directory, except that failure lines quote an excerpt
of an invalid answer, and of the input whose golden answer failed.
