"""The Setup screen's Configuration section: read and edit the active `.env` (AD-18).

`read()` lists every editable key (secrets as set or not, never their value; a key the
process env sets as read-only), the curated model suggestions, and the file's path.
`update()` writes the values through `settings.update_config`, which validates the merged
file first and writes nothing when it refuses; the refusal is a `validation_failed` AppError
whose details name each key, never a value. Nothing reloads: the app reads its config at
startup, so every save answers `restartRequired`.
"""

from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any, Literal, TypedDict

from language_lab.domain.errors import AppError, ErrorCode
from language_lab.model_catalog import SPEECH_MODELS, TEXT_MODELS
from language_lab.settings import (
    ConfigField,
    ConfigUpdateError,
    active_config_path,
    config_fields,
    update_config,
)


class Suggestions(TypedDict):
    text: list[dict[str, Any]]
    speech: list[dict[str, Any]]


class ConfigView(TypedDict):
    fields: list[ConfigField]
    suggestions: Suggestions
    path: str


class UpdateResult(TypedDict):
    restartRequired: Literal[True]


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
    )


class ConfigService:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path  # None: the current mode's `.env`, resolved on each request

    @property
    def path(self) -> Path:
        return self._path or active_config_path()

    def read(self) -> ConfigView:
        path = self.path
        return ConfigView(fields=config_fields(path), suggestions=_suggestions(), path=str(path))

    def update(self, values: Mapping[str, str]) -> UpdateResult:
        """Raises `AppError(VALIDATION_FAILED)` with `details.fields` naming each refused key."""
        try:
            update_config(self.path, values)
        except ConfigUpdateError as exc:
            raise AppError(ErrorCode.VALIDATION_FAILED, {"fields": exc.errors}) from exc
        return UpdateResult(restartRequired=True)
