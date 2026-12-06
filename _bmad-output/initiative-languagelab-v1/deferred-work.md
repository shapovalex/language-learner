- source_plan: none
  summary: Hugging Face local models as evaluator candidates — download a model from the Hugging Face Hub and run it locally so it can be evaluated against the golden datasets alongside OpenRouter models.
  evidence: Split from the translation-model evaluator intent (2026-12-04); it ships on its own on top of the evaluator core and brings heavy local-inference dependencies.
- source_plan: `_bmad-output/initiative-languagelab-v1/plan-evaluator-busy-retry.md`
  summary: The evaluator UI's "Ask reference" runs inline in the HTTP request with busy retries, so under OpenRouter throttling one click can block for up to about 27 minutes with no progress shown; give it fewer retries or run it in the background with a visible waiting state.
  evidence: Review pass 1 of the busy-retry plan; the plan's frozen Boundaries pass busy_retries to Ask reference, so changing that needs the user's decision.
- source_plan: none
  summary: Remove every reference to Mac Mini, Tailscale-specific hostnames, and the author's personal setup from docs, UI copy, env.example, and tests so the app reads as general-purpose.
  evidence: Split from the "make the app less geeky" intent (2026-12-05); independent text/doc cleanup that ships on its own.
- source_plan: none
  summary: Let users edit every configuration value (keys, Azure region, Anki prefix/URL, models, host/port) from a Setup screen in the UI, persisting to the same .env file.
  evidence: Split from the "make the app less geeky" intent (2026-12-05); depends on Azure becoming optional and on the model default lists, so it follows those.
- source_plan: none
  summary: Ship curated default model lists — text models including anthropic/claude-opus-5.5 plus candidates from other labs, each tagged speed or quality, and text-to-speech models picked from Artificial Analysis rankings — selectable in configuration.
  evidence: Split from the "make the app less geeky" intent (2026-12-05); shippable on its own, feeds the config UI.
- source_plan: none
  summary: Add an in-app Help section covering the learning method, how to obtain OpenRouter and Azure keys, and how to install and configure Anki with AnkiConnect.
  evidence: Split from the "make the app less geeky" intent (2026-12-05); best written last so it describes the config UI and optional Azure as built.
