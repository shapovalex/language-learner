"""Application configuration (AD-18): the only module that reads the environment or a `.env`."""

import os
import re
from collections.abc import Mapping
from importlib.resources import files
from pathlib import Path
from typing import Annotated, Literal, Self, TypedDict

from pydantic import (
    Field,
    SecretStr,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticUseDefault
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ENV_PREFIX = "LANGUAGE_LAB_"
DEV_ENV = f"{ENV_PREFIX}DEV"
HOME_ENV_RELATIVE = Path(".config/language-lab/.env")
RELEASE_PREFIX = "LanguageLab"  # dev mode may never write this Prefix (AD-4, Q5)
PREFIX_PATTERN = r"^[A-Za-z][A-Za-z0-9]*$"
DEV_PREFIX = "LanguageLabDev"  # what a created dev config uses, so it passes the dev-prefix rule

# The config template, shipped in the package: the one source of truth for a new `.env`.
TEMPLATE = files("language_lab") / "env.example"

# What first-start setup asks for, in order: (key, secret). Secrets are read without echo.
# Azure Speech is optional (pronunciation assessment, or a language's speech set to `azure`),
# so only the OpenRouter key is asked for.
NECESSARY_KEYS: tuple[tuple[str, bool], ...] = (("OPENROUTER_API_KEY", True),)

# An Azure Speech region as it appears in the service's host names, e.g. westeurope
AZURE_REGION_PATTERN = r"[a-z0-9-]+"


def azure_speech_configured(key: str, region: str) -> bool:
    """Whether Azure Speech can be called: a key, and a region in host-name form. The one rule
    both the settings (readiness, capabilities) and the Azure adapter apply.
    """
    return bool(key and re.fullmatch(AZURE_REGION_PATTERN, region))


# Where a language's speech comes from
type TtsProvider = Literal["openrouter", "azure"]
DEFAULT_TTS_MODEL = "microsoft/mai-voice-2.1"
DEFAULT_EN_VOICE = "en-US-Harper:MAI-Voice-2.1"
DEFAULT_FR_VOICE = "fr-FR-Soleil:MAI-Voice-2.1"

# Characters an unquoted dotenv value cannot carry unchanged: quotes, comments, escapes, and
# `$` (python-dotenv interpolates `${VAR}`). Whitespace and control characters are checked apart.
_UNSAFE_CHARS = frozenset("'\"`#\\$")


class ConfigError(ValueError):
    """The configuration file the current mode needs is missing, unreadable, or not creatable."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX,
        env_file_encoding="utf-8",
        extra="ignore",
        validate_by_name=True,
        validate_by_alias=True,
    )

    host: str = "127.0.0.1"  # loopback by default (R-12)
    port: int = 8787
    public_host: str | None = None
    dev: bool = False

    anki_connect_url: str = Field("http://127.0.0.1:8765", validation_alias="ANKI_CONNECT_URL")
    anki_prefix: str = Field(RELEASE_PREFIX, validation_alias="ANKI_PREFIX", pattern=PREFIX_PATTERN)
    azure_speech_key: SecretStr = Field(SecretStr(""), validation_alias="AZURE_SPEECH_KEY")
    azure_speech_region: str = Field("", validation_alias="AZURE_SPEECH_REGION")
    openrouter_api_key: SecretStr = Field(SecretStr(""), validation_alias="OPENROUTER_API_KEY")
    openrouter_models: Annotated[list[str], NoDecode] = Field(
        default_factory=list, validation_alias="OPENROUTER_MODELS"
    )
    openrouter_tts_model: str = Field(DEFAULT_TTS_MODEL, validation_alias="OPENROUTER_TTS_MODEL")
    tts_en_provider: TtsProvider = Field("openrouter", validation_alias="TTS_EN_PROVIDER")
    tts_en_voice: str = Field(DEFAULT_EN_VOICE, validation_alias="TTS_EN_VOICE")
    tts_fr_provider: TtsProvider = Field("openrouter", validation_alias="TTS_FR_PROVIDER")
    tts_fr_voice: str = Field(DEFAULT_FR_VOICE, validation_alias="TTS_FR_VOICE")

    @property
    def azure_configured(self) -> bool:
        """The Azure Speech key and a well-formed region are set: pronunciation assessment
        is on (`azure_speech_configured`).
        """
        return azure_speech_configured(
            self.azure_speech_key.get_secret_value(), self.azure_speech_region
        )

    @field_validator("public_host", mode="before")
    @classmethod
    def _blank_public_host_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator(
        "openrouter_tts_model",
        "tts_en_provider",
        "tts_en_voice",
        "tts_fr_provider",
        "tts_fr_voice",
        mode="before",
    )
    @classmethod
    def _blank_speech_value_is_default(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            raise PydanticUseDefault
        return value.strip() if isinstance(value, str) else value

    @field_validator("openrouter_models", mode="before")
    @classmethod
    def _split_models(cls, value: object) -> object:
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    @model_validator(mode="after")
    def _dev_never_uses_release_prefix(self) -> Self:
        if self.dev and self.anki_prefix.casefold() == RELEASE_PREFIX.casefold():
            raise ValueError(
                f"ANKI_PREFIX must not be {RELEASE_PREFIX} (any case) when {DEV_ENV} is on; "
                "use a dev Prefix such as LanguageLabDev"
            )
        return self


class _DevFlag(TypedDict, total=False):
    LANGUAGE_LAB_DEV: bool


def is_dev_mode() -> bool:
    """Whether `LANGUAGE_LAB_DEV` is on in the process env.

    Parsed with the same rules as `Settings.dev`. Raises `ValidationError` if invalid.
    """
    # Settings matches env keys case-insensitively (later keys win), so match the same way.
    env = {key.lower(): value for key, value in os.environ.items()}
    raw = env.get(DEV_ENV.lower())
    if raw is None:
        return False
    return TypeAdapter(_DevFlag).validate_python({DEV_ENV: raw})[DEV_ENV]


def config_path(dev: bool) -> Path:
    """`./.env` in dev mode, `~/.config/language-lab/.env` otherwise. Resolved at call time."""
    return Path.cwd() / ".env" if dev else Path.home() / HOME_ENV_RELATIVE


def active_config_path() -> Path:
    """The `.env` the current mode reads: `config_path()` for `LANGUAGE_LAB_DEV`."""
    return config_path(is_dev_mode())


def is_safe_value(value: str) -> bool:
    """Whether `value` can be written as an unquoted `KEY=value` line and read back unchanged."""
    return all(ch.isprintable() and not ch.isspace() and ch not in _UNSAFE_CHARS for ch in value)


def render_config(dev: bool, values: Mapping[str, str]) -> str:
    """The template with each `KEY=` line in `values` set to its value.

    Dev mode also sets `ANKI_PREFIX` to the dev Prefix. Every other line is the template's.
    Raises `ValueError` for an unknown key or a value `is_safe_value()` rejects.
    """
    replace = dict(values)
    if dev:
        replace.setdefault("ANKI_PREFIX", DEV_PREFIX)
    text = TEMPLATE.read_text(encoding="utf-8")
    for key, value in replace.items():
        if not is_safe_value(value):
            raise ValueError(f"{key}: value cannot be written to a .env file unquoted")
        # A safe value has no backslash, so it is literal as a replacement string.
        text, count = re.subn(rf"^{re.escape(key)}=.*$", f"{key}={value}", text, flags=re.M)
        if count != 1:
            raise ValueError(f"{key}: not a key of the config template")
    return text


def create_config(path: Path, text: str) -> None:
    """Write `text` to a new file at `path`, mode 0600, creating its parent directories.

    Never touches an existing file. Raises `ConfigError` naming `path` on any OS failure,
    including `path` already existing.
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError as exc:
        raise ConfigError(f"cannot create config at {path}: {exc.strerror}") from exc
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
    except OSError as exc:
        path.unlink(missing_ok=True)  # ours: O_EXCL created it; leave no half-written config
        raise ConfigError(f"cannot create config at {path}: {exc.strerror}") from exc


def load_settings(path: Path | None = None) -> Settings:
    """Settings from `path`, by default the current mode's `.env`; the process env overrides
    the file.

    Raises `ConfigError` if that file is missing or unreadable, and `ValidationError` if a
    value is invalid.
    """
    path = path or active_config_path()
    if not path.is_file():
        raise ConfigError(f"no config at {path}: not a regular file")
    try:
        return Settings(_env_file=path)
    except OSError as exc:
        raise ConfigError(f"cannot read config at {path}: {exc.strerror}") from exc


def _env_key(field_or_alias: str) -> str:
    field = Settings.model_fields.get(field_or_alias)
    if field is None:
        return field_or_alias
    alias = field.validation_alias
    return alias if isinstance(alias, str) else f"{ENV_PREFIX}{field_or_alias}".upper()


def describe_errors(exc: ValidationError) -> list[str]:
    """One `<ENV_KEY>: <message>` line per error. Never includes the input value (R-06)."""
    lines = []
    for error in exc.errors(include_input=False, include_url=False):
        loc = error["loc"]
        msg = error["msg"].removeprefix("Value error, ")
        # A model-level error has no loc; its message names the key itself.
        lines.append(f"{_env_key(str(loc[0]))}: {msg}" if loc else msg)
    return lines
