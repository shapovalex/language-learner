"""Speech port fakes: a controlled Tts catalog and synthesis, and a controlled Assessor, without
provider calls. `FakeSpeech` is both, for tests that use one object for each. `FakeVoiceCatalog`
stands in for the Setup screen's live voice lists.
"""

from language_lab.adapters.openrouter.speech import voices_for
from language_lab.domain.audio import Voice
from language_lab.domain.errors import AppError, ErrorCode
from language_lab.domain.pronunciation import Assessment
from tests.support.audio import EN_VOICE, FR_FR_VOICE, FR_VOICE, MP3


class FakeTts:
    def __init__(self, data: bytes = MP3, *, error: ErrorCode | None = None) -> None:
        self.data = data
        self.error = error
        self.requests: list[tuple[str, str, str]] = []
        self.voice_requests: list[tuple[str, ...]] = []

    async def voices(self, locales: tuple[str, ...]) -> list[Voice]:
        self.voice_requests.append(locales)
        # Returned in the given locale order, as the port promises; the adapters' own
        # ordering is covered in tests/integration/test_azure_speech.py and
        # tests/integration/test_openrouter_speech.py
        catalog = [
            (FR_FR_VOICE, "fr-FR", "Denise"),
            (EN_VOICE, "en-US", "Andrew"),
            (FR_VOICE, "fr-CA", "Sylvie"),
        ]
        found = [
            Voice(name=name, locale=tag, display_name=label)
            for name, tag, label in catalog
            if tag in locales
        ]
        return sorted(found, key=lambda voice: locales.index(voice.locale))

    async def synthesize(self, locale: str, voice: str, target: str) -> bytes:
        self.requests.append((locale, voice, target))
        if self.error is not None:
            raise AppError(self.error)
        return self.data


class FakeAssessor:
    def __init__(self, *, error: ErrorCode | None = None) -> None:
        self.error = error
        self.assessments: list[dict[str, object]] = []
        self.assessment: Assessment | None = None

    async def assess(self, locale: str, target: str, wav: bytes) -> Assessment | None:
        self.assessments.append({"locale": locale, "target": target, "wav": wav})
        if self.error is not None:
            raise AppError(self.error)
        return self.assessment


class FakeSpeech(FakeTts, FakeAssessor):
    """A FakeTts and a FakeAssessor in one, sharing `error`."""

    def __init__(self, data: bytes = MP3, *, error: ErrorCode | None = None) -> None:
        FakeTts.__init__(self, data, error=error)
        self.assessments = []
        self.assessment = None


# What the fake providers offer: OpenRouter per speech model (the raw voice values, read with the
# adapter's own locale rules), Azure as (name, locale, display name)
OPENROUTER_VOICES: dict[str, list[str]] = {
    "microsoft/mai-voice-2.1": [
        "en-US-Harper:MAI-Voice-2.1",
        "en-US-Jasper:MAI-Voice-2.1",
        "fr-FR-Soleil:MAI-Voice-2.1",
        "fr-FR-Marc:MAI-Voice-2.1",
    ],
    "microsoft/mai-voice-2.1-flash": [
        "en-US-Harper:MAI-Voice-2.1-Flash",
        "fr-FR-Soleil:MAI-Voice-2.1-Flash",
    ],
    "elevenlabs/eleven-v4-turbo": ["sarah", "alice", "george"],
    "elevenlabs/eleven-v4": ["sarah", "alice", "george", "jessica"],
    "elevenlabs/eleven-v3": ["sarah", "alice", "george"],  # not in the catalog: a custom ID
    "mistralai/voxtral-mini-tts-3-0": ["en_jane_calm", "en_paul_neutral", "fr_marie_neutral"],
}
AZURE_VOICES: list[tuple[str, str, str]] = [
    ("en-US-AndrewNeural", "en-US", "Andrew"),
    ("fr-FR-DeniseNeural", "fr-FR", "Denise"),
    ("fr-CA-SylvieNeural", "fr-CA", "Sylvie"),
    ("fr-CA-JeanNeural", "fr-CA", "Jean"),
]


class FakeVoiceCatalog:
    """A VoiceCatalog without provider calls. `calls` records each `(provider, model, locales)`;
    `error`, when set, is raised (as AppError with `details`) for every call. An OpenRouter model
    it doesn't know fails as the adapter does.
    """

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, tuple[str, ...]]] = []
        self.error: ErrorCode | None = None
        self.details: dict[str, object] | None = None

    async def list(self, provider: str, model: str, locales: tuple[str, ...]) -> list[Voice]:
        self.calls.append((provider, model, locales))
        if self.error is not None:
            raise AppError(self.error, self.details)
        if provider == "azure":
            found = [Voice(n, loc, label) for n, loc, label in AZURE_VOICES if loc in locales]
            return sorted(found, key=lambda voice: locales.index(voice.locale))
        if model not in OPENROUTER_VOICES:
            raise AppError(ErrorCode.TTS_FAILED)
        return voices_for(OPENROUTER_VOICES[model], locales)
