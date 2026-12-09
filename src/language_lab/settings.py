"""Application configuration (AD-18): the only module that reads the environment or a `.env`."""

import os
import re
import tempfile
from collections.abc import Mapping
from importlib.resources import files
from pathlib import Path
from typing import Annotated, Literal, NotRequired, Self, TypedDict

from dotenv import dotenv_values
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

from language_lab.domain.catalog import (
    DEFAULT_CARD_FRONT,
    DEFAULT_NATIVE_LANGUAGE,
    NATIVE_LANGUAGES,
    CardFront,
    Language,
)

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

# What the Setup screen's Configuration section edits: every key of the template, in its order,
# but LANGUAGE_LAB_DEV, which decides which file is read and so lives in the process env only.
EDITABLE_KEYS: tuple[str, ...] = (
    "NATIVE_LANGUAGE",
    "CARD_FRONT_EN",
    "CARD_FRONT_FR",
    "LANGUAGE_LAB_HOST",
    "LANGUAGE_LAB_PORT",
    "LANGUAGE_LAB_PUBLIC_HOST",
    "ANKI_CONNECT_URL",
    "ANKI_PREFIX",
    "AZURE_SPEECH_KEY",
    "AZURE_SPEECH_REGION",
    "OPENROUTER_API_KEY",
    "OPENROUTER_MODELS",
    "OPENROUTER_TTS_MODEL",
    "TTS_EN_PROVIDER",
    "TTS_EN_VOICE",
    "TTS_FR_PROVIDER",
    "TTS_FR_VOICE",
)
# Keys a Setup save can't apply to the running app: a change needs a restart. Every other
# editable key (the providers') applies at once.
RESTART_KEYS: tuple[str, ...] = (
    "LANGUAGE_LAB_HOST",
    "LANGUAGE_LAB_PORT",
    "LANGUAGE_LAB_PUBLIC_HOST",
    "ANKI_CONNECT_URL",
    "ANKI_PREFIX",
)
# Never sent to the browser: the screen learns only whether each is set
SECRET_KEYS: frozenset[str] = frozenset({"AZURE_SPEECH_KEY", "OPENROUTER_API_KEY"})
UNSAFE_VALUE_MESSAGE = (
    "no whitespace, quotes, backticks, #, $, backslashes, or control or non-printable characters"
)

# An Azure Speech region as it appears in the service's host names, e.g. westeurope
AZURE_REGION_PATTERN = r"[a-z0-9-]+"


def azure_speech_configured(key: str, region: str) -> bool:
    """Whether Azure Speech can be called: a key, and a region in host-name form. The one rule
    both the settings (readiness, capabilities) and the Azure adapter apply.
    """
    return bool(key and re.fullmatch(AZURE_REGION_PATTERN, region))


# Where a language's speech comes from
type TtsProvider = Literal["openrouter", "azure"]
DEFAULT_TTS_MODEL = "elevenlabs/eleven-v4"
DEFAULT_EN_VOICE = "jessica"
DEFAULT_FR_VOICE = "alice"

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

    # The learner's language, a code of NATIVE_LANGUAGES: what the model writes meanings in
    native_language: str = Field(DEFAULT_NATIVE_LANGUAGE, validation_alias="NATIVE_LANGUAGE")
    # What each language's Vocabulary Produce and Write fronts prompt with (the Anki templates)
    card_front_en: CardFront = Field(DEFAULT_CARD_FRONT, validation_alias="CARD_FRONT_EN")
    card_front_fr: CardFront = Field(DEFAULT_CARD_FRONT, validation_alias="CARD_FRONT_FR")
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

    @property
    def card_fronts(self) -> Mapping[Language, CardFront]:
        """Each Language's Vocabulary Produce and Write front (`build_manifest`)."""
        return {Language.EN: self.card_front_en, Language.FR: self.card_front_fr}

    @field_validator("public_host", mode="before")
    @classmethod
    def _blank_public_host_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator(
        "native_language",
        "card_front_en",
        "card_front_fr",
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

    @field_validator("native_language")
    @classmethod
    def _known_native_language(cls, value: str) -> str:
        if value not in NATIVE_LANGUAGES:
            raise ValueError(f"must be one of {', '.join(NATIVE_LANGUAGES)}")
        return value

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


class ConfigUpdateError(ValueError):
    """A config update that was refused, nothing written: `errors` maps each key to its reason.

    No reason carries the value (R-06).
    """

    def __init__(self, errors: Mapping[str, str]) -> None:
        super().__init__("; ".join(f"{key}: {msg}" for key, msg in errors.items()))
        self.errors = dict(errors)


class ConfigField(TypedDict):
    key: str
    secret: bool
    env: bool  # set in the process env, which overrides the file: read-only on the screen
    value: NotRequired[str]  # a non-secret's value: the file's, the env's, else the default
    set: NotRequired[bool]  # a secret's: whether it has a non-empty value


def _field_names() -> dict[str, str]:
    """Each Settings field's env key -> its field name."""
    return {_env_key(name): name for name in Settings.model_fields}


def _environ() -> dict[str, str]:
    """The process env with upper-cased keys, matched as Settings matches them (later wins)."""
    return {key.upper(): value for key, value in os.environ.items()}


def env_overridden_keys() -> frozenset[str]:
    """The editable keys the process env sets: they override the file, so they aren't editable."""
    environ = _environ()
    return frozenset(key for key in EDITABLE_KEYS if key in environ)


def read_config(path: Path) -> dict[str, str]:
    """The `KEY=value` pairs of the `.env` at `path`, as Settings reads them; none if missing.

    Raises `ConfigError` if the file exists but can't be read.
    """
    if not path.is_file():
        return {}
    try:
        return {key: value or "" for key, value in dotenv_values(path, encoding="utf-8").items()}
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"cannot read config at {path}") from exc


def _default_text(key: str) -> str:
    """The value Settings uses for `key` when neither the file nor the env sets it."""
    default = Settings.model_fields[_field_names()[key]].get_default(call_default_factory=True)
    if isinstance(default, SecretStr):
        return default.get_secret_value()
    if isinstance(default, list):
        return ",".join(default)
    if isinstance(default, bool):
        return "1" if default else ""
    return "" if default is None else str(default)


def config_fields(path: Path) -> list[ConfigField]:
    """Every editable key as the screen shows it, in template order. A secret carries only
    whether it is set; a key the process env sets is marked `env` and shows the env's value.
    """
    current = read_config(path)
    environ = _environ()
    fields: list[ConfigField] = []
    for key in EDITABLE_KEYS:
        env = key in environ
        if env:
            value = environ[key]
        elif key in current:
            value = current[key]
        else:
            value = _default_text(key)
        field = ConfigField(key=key, secret=key in SECRET_KEYS, env=env)
        if key in SECRET_KEYS:
            field["set"] = bool(value)
        else:
            field["value"] = value
        fields.append(field)
    return fields


def field_errors(exc: ValidationError) -> dict[str, str]:
    """`describe_errors` keyed by env key: one message per key, never the input value (R-06)."""
    errors: dict[str, str] = {}
    for error in exc.errors(include_input=False, include_url=False):
        loc = error["loc"]
        msg = error["msg"].removeprefix("Value error, ")
        if loc:
            key = _env_key(str(loc[0]))
        else:  # a model-level error: its message starts with the key it is about
            key = next((k for k in EDITABLE_KEYS if msg.startswith(f"{k} ")), "config")
            msg = msg.removeprefix(f"{key} ")
        errors.setdefault(key, msg)
    return errors


def _write_atomic(path: Path, text: str) -> None:
    """Replace `path` with `text` through a temp file in its directory, mode 0600. A symlink is
    followed, so the file it points at is the one replaced. Raises `ConfigError` naming `path`.
    """
    target = path.resolve() if path.is_symlink() else path
    tmp: str | None = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, target)
    except OSError as exc:
        if tmp is not None:
            Path(tmp).unlink(missing_ok=True)
        raise ConfigError(f"cannot write config at {path}: {exc.strerror}") from exc


def update_config(path: Path, values: Mapping[str, str]) -> Settings:
    """Set `values` in the `.env` at `path` and return the Settings it will start with.

    The file's values merged with `values` are validated first (the process env still
    overrides the file, as at startup); a refused update writes nothing. A blank secret keeps
    the current one. A key the file has is replaced in place (every copy of it); a missing one
    is appended. Comments, order and unknown lines are kept. The file is replaced atomically,
    mode 0600.

    Raises `ConfigUpdateError` naming each refused key (not editable, set by the process env,
    a value `is_safe_value()` rejects, or one Settings rejects), and `ConfigError` if the file
    can't be read or written.
    """
    environ_keys = env_overridden_keys()
    errors: dict[str, str] = {}
    for key, value in values.items():
        if key not in EDITABLE_KEYS:
            errors[key] = "not a key the Setup screen can change"
        elif key in environ_keys:
            errors[key] = "set by environment; change it there"
        elif not is_safe_value(value):
            errors[key] = UNSAFE_VALUE_MESSAGE
    if errors:
        raise ConfigUpdateError(errors)

    updates = {k: v for k, v in values.items() if not (k in SECRET_KEYS and v == "")}
    merged = {**read_config(path), **updates}
    environ = _environ()
    names = _field_names()
    kwargs = {names[k]: v for k, v in merged.items() if k in names and k not in environ}
    try:
        settings = Settings(_env_file=None, **kwargs)  # type: ignore[arg-type]
    except ValidationError as exc:
        raise ConfigUpdateError(field_errors(exc)) from exc

    if updates:
        try:
            text = path.read_text(encoding="utf-8") if path.is_file() else ""
        except (OSError, UnicodeDecodeError) as exc:
            raise ConfigError(f"cannot read config at {path}") from exc
        for key, value in updates.items():
            line = f"{key}={value}"
            # Every form python-dotenv reads: `export KEY=`, spaces around the key or `=`
            pattern = rf"^[ \t]*(?:export[ \t]+)?{re.escape(key)}[ \t]*=.*$"
            text, count = re.subn(pattern, lambda _, line=line: line, text, flags=re.M)
            if count == 0:
                if text and not text.endswith("\n"):
                    text += "\n"
                text += f"{line}\n"
        _write_atomic(path, text)
    return settings
