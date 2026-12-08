"""The curated model suggestions the Setup screen offers: OpenRouter text and speech models.

Shipped in the package and never fetched at runtime. Each model is tagged `quality` or
`speed`; the screen labels it `<name> (<tag>)`, and "Custom…" takes any other ID.

Evidence, read 2026-12-05:

- Text: every model here scored with no errors on the evaluator's quick tier (120 cases each,
  `evals/runs/`), mean score / median latency: claude-opus-5.5 4.34 / 3.2 s, gpt-6.2-sol
  4.34 / 2.5 s, gpt-6-luna 4.09 / 3.3 s, gpt-5.6-luna 4.00 / 2.3 s, gemma-4-31b-it 3.79 /
  0.9 s, claude-haiku-5.5 3.65 / 3.0 s. Left out: gpt-6.2-astra (every case errored) and the
  Qwen models (3.33 or lower).
- Speech: every model is on OpenRouter's speech models list and returns MP3 (Gemini's speech
  models return PCM or WAV only, so none is here). Artificial Analysis Speech Arena:
  eleven-v4-turbo #2, Elo 1346, $40 per 1M characters; eleven-v4 #4, Elo 1339, $80;
  voxtral-mini-tts-3-0 #21, Elo 1211, $13. mai-voice-2.1 and mai-voice-2.1-flash are unranked;
  their voices are tagged with a locale. The ElevenLabs voices are untagged and multilingual.
"""

from dataclasses import dataclass
from typing import Literal

from language_lab.settings import DEFAULT_EN_VOICE, DEFAULT_FR_VOICE, DEFAULT_TTS_MODEL

type Tag = Literal["quality", "speed"]
TAGS: tuple[Tag, ...] = ("quality", "speed")


@dataclass(frozen=True)
class TextModel:
    id: str  # the OpenRouter model ID, e.g. anthropic/claude-opus-5.5
    lab: str
    tag: Tag
    note: str

    @property
    def label(self) -> str:
        """What the dropdown shows: `claude-opus-5.5 (quality)`."""
        return f"{self.id.split('/', 1)[-1]} ({self.tag})"


@dataclass(frozen=True)
class SpeechModel:
    id: str
    lab: str
    tag: Tag
    note: str
    en_voice: str  # the voices the screen prefills when this model is picked
    fr_voice: str

    @property
    def label(self) -> str:
        return f"{self.id.split('/', 1)[-1]} ({self.tag})"


TEXT_MODELS: tuple[TextModel, ...] = (
    TextModel("anthropic/claude-opus-5.5", "Anthropic", "quality", "Score 4.34, 3.2 s"),
    TextModel("openai/gpt-6.2-sol", "OpenAI", "quality", "Score 4.34, 2.5 s"),
    TextModel("openai/gpt-6-luna", "OpenAI", "quality", "Score 4.09, 3.3 s"),
    TextModel("anthropic/claude-haiku-5.5", "Anthropic", "speed", "Score 3.65, 3.0 s"),
    TextModel("openai/gpt-5.6-luna", "OpenAI", "speed", "Score 4.00, 2.3 s"),
    TextModel("google/gemma-4-31b-it", "Google", "speed", "Score 3.79, 0.9 s"),
)

SPEECH_MODELS: tuple[SpeechModel, ...] = (
    SpeechModel(
        DEFAULT_TTS_MODEL,
        "ElevenLabs",
        "quality",
        "Default. Speech Arena #4, $80 per 1M characters",
        DEFAULT_EN_VOICE,
        DEFAULT_FR_VOICE,
    ),
    SpeechModel(
        "elevenlabs/eleven-v4-turbo",
        "ElevenLabs",
        "quality",
        "Speech Arena #2, $40 per 1M characters",
        "sarah",
        "alice",
    ),
    SpeechModel(
        "microsoft/mai-voice-2.1",
        "Microsoft",
        "quality",
        "Voices per locale",
        "en-US-Harper:MAI-Voice-2.1",
        "fr-FR-Soleil:MAI-Voice-2.1",
    ),
    SpeechModel(
        "microsoft/mai-voice-2.1-flash",
        "Microsoft",
        "speed",
        "Voices per locale",
        "en-US-Harper:MAI-Voice-2.1-Flash",
        "fr-FR-Soleil:MAI-Voice-2.1-Flash",
    ),
    SpeechModel(
        "mistralai/voxtral-mini-tts-3-0",
        "Mistral",
        "speed",
        "Speech Arena #21, $13 per 1M characters",
        "en_paul_neutral",
        "fr_marie_neutral",
    ),
)
