"""The Setup screen's Configuration section: read and edit the active `.env` (AD-18).

`read()` lists every editable key (secrets as set or not, never their value; a key the
process env sets as read-only), the curated model suggestions, and the file's path.
`update()` writes the values through `settings.update_config`, which validates the merged
file first and writes nothing when it refuses; the refusal is a `validation_failed` AppError
whose details name each key, never a value. A save hands the Settings it will start with to
`on_saved`, which applies the native language, card front and provider keys to the running app
at once (a card front reaches Anki through Setup's template repair); the
server and Anki keys (`RESTART_KEYS`) still need a restart, so a save answers `restartRequired`
when it changes one of them, and so does every later save until the process restarts. Nothing
watches the file: only a save applies. `voices()` lists what a provider (and speech model)
offers a language, through the `VoiceCatalog`, for the screen's voice dropdowns.
"""

from collections.abc import Callable, Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any, TypedDict

from language_lab.domain.catalog import LOCALES, NATIVE_LANGUAGES, CardFront, Language
from language_lab.domain.errors import AppError, ErrorCode
from language_lab.features.config.voices import SavedConfigVoiceCatalog, VoiceCatalog
from language_lab.model_catalog import SPEECH_MODELS, TEXT_MODELS
from language_lab.settings import (
    RESTART_KEYS,
    UNSAFE_VALUE_MESSAGE,
    ConfigField,
    ConfigUpdateError,
    Settings,
    TtsProvider,
    active_config_path,
    config_fields,
    is_safe_value,
    update_config,
)


class Suggestions(TypedDict):
    text: list[dict[str, Any]]
    speech: list[dict[str, Any]]
    nativeLanguages: list[dict[str, str]]  # `{id, label}` per NATIVE_LANGUAGES code, in order
    cardFronts: list[dict[str, str]]  # `{id, label}` per CardFront, the default first


class ConfigView(TypedDict):
    fields: list[ConfigField]
    suggestions: Suggestions
    path: str


class UpdateResult(TypedDict):
    restartRequired: bool  # the save changed a server or Anki key (RESTART_KEYS)


class VoiceView(TypedDict):
    name: str
    locale: str
    displayName: str


class VoicesView(TypedDict):
    voices: list[VoiceView]


_CARD_FRONT_LABELS: Mapping[CardFront, str] = {
    CardFront.TRANSLATION: "Translation in your language",
    CardFront.EXPLANATION: "Explanation in the card's language",
}


def _suggestions() -> Suggestions:
    return Suggestions(
        text=[{**asdict(model), "label": model.label} for model in TEXT_MODELS],
        speech=[
            {
                "id": model.id,
                "lab": model.lab,
                "tag": model.tag,
                "note": model.note,
                "label": model.label,
                "enVoice": model.en_voice,
                "frVoice": model.fr_voice,
            }
            for model in SPEECH_MODELS
        ],
        nativeLanguages=[{"id": code, "label": name} for code, name in NATIVE_LANGUAGES.items()],
        cardFronts=[{"id": str(front), "label": _CARD_FRONT_LABELS[front]} for front in CardFront],
    )


class ConfigService:
    def __init__(
        self,
        path: Path | None = None,
        voices: VoiceCatalog | None = None,
        on_saved: Callable[[Settings], None] | None = None,
    ) -> None:
        """`on_saved`: called with the Settings each successful save will start with."""
        self._path = path  # None: the current mode's `.env`, resolved on each request
        self._voices = voices if voices is not None else SavedConfigVoiceCatalog(path)
        self._on_saved = on_saved
        # Once a save changed a server or Anki key, the running app differs from the file until
        # a restart: every later save says so too
        self._restart_pending = False

    @property
    def path(self) -> Path:
        return self._path or active_config_path()

    def read(self) -> ConfigView:
        path = self.path
        return ConfigView(fields=config_fields(path), suggestions=_suggestions(), path=str(path))

    def update(self, values: Mapping[str, str]) -> UpdateResult:
        """Raises `AppError(VALIDATION_FAILED)` with `details.fields` naming each refused key;
        a refused save writes and applies nothing.
        """
        path = self.path
        # What each key reads as now (the file's value, else the default), to tell a change
        before = {f["key"]: f.get("value") for f in config_fields(path)}
        try:
            settings = update_config(path, values)
        except ConfigUpdateError as exc:
            raise AppError(ErrorCode.VALIDATION_FAILED, {"fields": exc.errors}) from exc
        if self._on_saved is not None:
            self._on_saved(settings)
        if any(key in values and values[key] != before.get(key) for key in RESTART_KEYS):
            self._restart_pending = True
        return UpdateResult(restartRequired=self._restart_pending)

    async def voices(self, provider: TtsProvider, language: Language, model: str) -> VoicesView:
        """`provider`'s voices for `language`'s locales. OpenRouter needs `model`: without one,
        `AppError(VALIDATION_FAILED)`, as for a model `is_safe_value` rejects (it reaches the
        log). A provider failure is `AppError(TTS_FAILED)`.
        """
        model = model.strip()
        if provider == "openrouter" and not model:
            raise AppError(
                ErrorCode.VALIDATION_FAILED, {"fields": {"model": "required for openrouter"}}
            )
        if model and not is_safe_value(model):
            raise AppError(ErrorCode.VALIDATION_FAILED, {"fields": {"model": UNSAFE_VALUE_MESSAGE}})
        found = await self._voices.list(provider, model, LOCALES[language])
        return VoicesView(
            voices=[
                VoiceView(name=v.name, locale=v.locale, displayName=v.display_name) for v in found
            ]
        )
