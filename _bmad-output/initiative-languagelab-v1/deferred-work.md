- source_plan: none
  summary: Hugging Face local models as evaluator candidates — download a model from the Hugging Face Hub and run it locally so it can be evaluated against the golden datasets alongside OpenRouter models.
  evidence: Split from the translation-model evaluator intent (2026-12-04); it ships on its own on top of the evaluator core and brings heavy local-inference dependencies.
- source_plan: `_bmad-output/initiative-languagelab-v1/plan-evaluator-busy-retry.md`
  summary: The evaluator UI's "Ask reference" runs inline in the HTTP request with busy retries, so under OpenRouter throttling one click can block for up to about 27 minutes with no progress shown; give it fewer retries or run it in the background with a visible waiting state.
  evidence: Review pass 1 of the busy-retry plan; the plan's frozen Boundaries pass busy_retries to Ask reference, so changing that needs the user's decision.
