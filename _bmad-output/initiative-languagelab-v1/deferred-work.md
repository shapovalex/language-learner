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
