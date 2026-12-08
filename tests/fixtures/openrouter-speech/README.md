# OpenRouter speech models list

`models.json` is the public, keyless reply of `GET https://openrouter.ai/api/v1/audio/speech/models`
fetched on 2026-12-05, cut down to three models (descriptions shortened):

- `microsoft/mai-voice-2.1`: locale-tagged voices (`fr-FR-Marc:MAI-Voice-2.1`), no `fr-CA`
  voice. Not the app's default (eleven-v4), so tests replaying this list pin it.
- `elevenlabs/eleven-v3`: untagged voices (`george`, `sarah`, ...).
- `fish-audio/s1`: a `voice` parameter of type `unknown`, with no list of values.

No credential was used to fetch it. Synthesis replies in the tests reuse the locally encoded
silent MP3 clips from `../azure/`.
