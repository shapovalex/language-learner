"""Story 1.2: configuration from ~/.config/language-lab/.env."""

import os
import stat
from pathlib import Path

import pytest

from language_lab.settings import (
    NECESSARY_KEYS,
    ConfigError,
    create_config,
    is_safe_value,
    render_config,
)
from tests.support.app_env import config_values, dotenv_keys, settings_env_names
from tests.support.fixtures.settings import ConfigFiles, SettingsFactory, SettingsLoader

# The config template, shipped inside the package (the wheel's only copy).
ENV_EXAMPLE = Path(__file__).resolve().parents[2] / "src" / "language_lab" / "env.example"
RELEASE_PREFIX = "LanguageLab"  # AD-4 / epic note: dev mode may never write this Prefix
DEV_PREFIX = "LanguageLabDev"
DEV_ON = {"LANGUAGE_LAB_DEV": "1"}


@pytest.mark.p0
def test_release_mode_loads_home_config(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    """AC-1: release mode loads ~/.config/language-lab/.env with every A2 key."""
    values = config_values()
    config_files.write_home(values)

    settings = settings_loader()

    assert settings.anki_prefix == values["ANKI_PREFIX"]
    assert {
        "host": settings.host,
        "port": settings.port,
        "public_host": settings.public_host,
        "dev": settings.dev,
        "anki_connect_url": settings.anki_connect_url,
        "azure_speech_key": settings.azure_speech_key.get_secret_value(),
        "azure_speech_region": settings.azure_speech_region,
        "openrouter_api_key": settings.openrouter_api_key.get_secret_value(),
    } == {
        "host": values["LANGUAGE_LAB_HOST"],
        "port": int(values["LANGUAGE_LAB_PORT"]),
        "public_host": values["LANGUAGE_LAB_PUBLIC_HOST"],
        "dev": False,
        "anki_connect_url": values["ANKI_CONNECT_URL"],
        "azure_speech_key": values["AZURE_SPEECH_KEY"],
        "azure_speech_region": values["AZURE_SPEECH_REGION"],
        "openrouter_api_key": values["OPENROUTER_API_KEY"],
    }


@pytest.mark.p1
def test_unknown_keys_are_ignored(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    """AC-2: unknown keys in the .env, prefixed or not, don't break startup."""
    values = config_values(LANGUAGE_LAB_FUTURE_FLAG="on", SOME_OTHER_TOOL_TOKEN="abc123")
    config_files.write_home(values)

    settings = settings_loader()

    assert settings.anki_prefix == values["ANKI_PREFIX"]
    assert not hasattr(settings, "language_lab_future_flag")
    assert not hasattr(settings, "future_flag")


@pytest.mark.p1
def test_dev_flag_is_exposed(config_files: ConfigFiles, settings_loader: SettingsLoader) -> None:
    """AC-4: LANGUAGE_LAB_DEV=1 shows as `settings.dev`."""
    config_files.write_repo(config_values(ANKI_PREFIX=DEV_PREFIX))

    settings = settings_loader(env=DEV_ON)

    assert settings.dev is True


@pytest.mark.p0
def test_dev_mode_reads_repo_env_instead_of_home(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    """AC-5: dev mode reads ./.env, not ~/.config/language-lab/.env."""
    config_files.write_home(config_values())
    config_files.write_repo(config_values(ANKI_PREFIX=DEV_PREFIX))

    settings = settings_loader(env=DEV_ON)

    assert settings.anki_prefix == DEV_PREFIX


@pytest.mark.p0
def test_dev_mode_refuses_release_prefix(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    """AC-6: dev mode refuses ANKI_PREFIX=LanguageLab."""
    config_files.write_repo(config_values(ANKI_PREFIX=RELEASE_PREFIX))

    with pytest.raises(ValueError, match=r"(?i)anki_prefix"):
        settings_loader(env=DEV_ON)


@pytest.mark.p1
def test_openrouter_models_parse_in_order(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    """AC-7: OPENROUTER_MODELS, comma-separated, parses to a list in the configured order."""
    models = "anthropic/claude-sonnet-4.6, openai/gpt-5.6-luna ,google/gemini-3.5-flash-lite"
    config_files.write_home(config_values(OPENROUTER_MODELS=models))

    settings = settings_loader()

    assert settings.openrouter_models == [
        "anthropic/claude-sonnet-4.6",
        "openai/gpt-5.6-luna",
        "google/gemini-3.5-flash-lite",
    ]


@pytest.mark.p1
def test_env_example_documents_every_settings_field() -> None:
    """AC-8: every Settings field has its key in the config template."""
    missing = sorted(settings_env_names() - dotenv_keys(ENV_EXAMPLE))

    assert missing == []


# Green-phase backlog (ATDD checklist 1-2).


@pytest.mark.p1
@pytest.mark.parametrize("prefix", ["Language-Lab", "1Lab", "Lab::X", "Lang Lab", "", "Labé"])
def test_invalid_prefix_is_rejected(
    config_files: ConfigFiles, settings_loader: SettingsLoader, prefix: str
) -> None:
    """AC-3: ANKI_PREFIX must match ^[A-Za-z][A-Za-z0-9]*$ (AD-4)."""
    config_files.write_home(config_values(ANKI_PREFIX=prefix))

    with pytest.raises(ValueError, match="ANKI_PREFIX"):
        settings_loader()


@pytest.mark.p0
@pytest.mark.parametrize("prefix", ["LanguageLab", "languagelab", "LANGUAGELAB"])
def test_dev_mode_refuses_release_prefix_in_any_case(
    config_files: ConfigFiles, settings_loader: SettingsLoader, prefix: str
) -> None:
    """AC-6 / Q5: the release Prefix is refused in dev mode whatever its letter case."""
    config_files.write_repo(config_values(ANKI_PREFIX=prefix))

    with pytest.raises(ValueError, match="ANKI_PREFIX"):
        settings_loader(env=DEV_ON)


@pytest.mark.p0
def test_dev_mode_accepts_dev_prefix(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    """AC-6: LanguageLabDev is a valid dev Prefix."""
    config_files.write_repo(config_values(ANKI_PREFIX=DEV_PREFIX))

    assert settings_loader(env={"LANGUAGE_LAB_DEV": "true"}).anki_prefix == DEV_PREFIX


@pytest.mark.p1
def test_dev_flag_inside_release_file_still_refuses_release_prefix(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    """Design note: LANGUAGE_LAB_DEV=1 inside the home file fails safe."""
    config_files.write_home(config_values(ANKI_PREFIX=RELEASE_PREFIX, LANGUAGE_LAB_DEV="1"))

    with pytest.raises(ValueError, match="ANKI_PREFIX"):
        settings_loader()


@pytest.mark.p1
def test_release_prefix_is_accepted_in_release_mode(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    config_files.write_home(config_values(ANKI_PREFIX=RELEASE_PREFIX))

    assert settings_loader().anki_prefix == RELEASE_PREFIX


@pytest.mark.p1
def test_invalid_dev_flag_is_a_validation_error(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    config_files.write_home(config_values())
    config_files.write_repo(config_values(ANKI_PREFIX=DEV_PREFIX))

    with pytest.raises(ValueError, match="LANGUAGE_LAB_DEV"):
        settings_loader(env={"LANGUAGE_LAB_DEV": "maybe"})


@pytest.mark.p1
def test_dev_mode_does_not_load_home_only_keys(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    """AC-5: a key set only in the home file is not loaded in dev mode."""
    config_files.write_home(config_values())
    repo_values = config_values(ANKI_PREFIX=DEV_PREFIX)
    del repo_values["AZURE_SPEECH_REGION"]
    config_files.write_repo(repo_values)

    settings = settings_loader(env=DEV_ON)

    assert settings.azure_speech_region == ""


@pytest.mark.p1
def test_release_mode_ignores_cwd_env(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    """AC-5: release mode never reads ./.env."""
    home_values = config_values()
    config_files.write_home(home_values)
    config_files.write_repo(config_values(ANKI_PREFIX=DEV_PREFIX))

    assert settings_loader().anki_prefix == home_values["ANKI_PREFIX"]


@pytest.mark.p1
def test_process_env_overrides_file(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    config_files.write_home(config_values())

    assert settings_loader(env={"LANGUAGE_LAB_PORT": "9001"}).port == 9001


@pytest.mark.p2
@pytest.mark.parametrize(
    ("raw", "expected"), [("a, b ,c", ["a", "b", "c"]), ("", []), ("a,,b,", ["a", "b"])]
)
def test_openrouter_models_edge_cases(
    config_files: ConfigFiles, settings_loader: SettingsLoader, raw: str, expected: list[str]
) -> None:
    """AC-7: values are trimmed and blank entries dropped."""
    config_files.write_home(config_values(OPENROUTER_MODELS=raw))

    assert settings_loader().openrouter_models == expected


@pytest.mark.p1
def test_missing_home_file_is_fatal_in_release_mode(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    """Decision 2026-10-10: no home .env aborts, even when ./.env exists."""
    config_files.write_repo(config_values())

    with pytest.raises(ConfigError, match=str(config_files.home)):
        settings_loader()


@pytest.mark.p1
def test_missing_repo_file_is_fatal_in_dev_mode(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    """Decision 2026-10-10: no ./.env aborts dev mode, even when the home .env exists."""
    config_files.write_home(config_values())

    with pytest.raises(ConfigError, match=str(config_files.repo)):
        settings_loader(env=DEV_ON)


@pytest.mark.p1
def test_settings_without_file_uses_defaults(settings_factory: SettingsFactory) -> None:
    """R-12: Settings built directly still binds loopback:8787."""
    settings = settings_factory()

    assert (settings.host, settings.port, settings.anki_prefix) == (
        "127.0.0.1",
        8787,
        RELEASE_PREFIX,
    )


@pytest.mark.p1
def test_repr_and_str_hide_secrets(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    """R-06: SecretStr keeps both keys out of repr and str."""
    values = config_values()
    config_files.write_home(values)

    settings = settings_loader()

    for text in (repr(settings), str(settings)):
        assert values["AZURE_SPEECH_KEY"] not in text
        assert values["OPENROUTER_API_KEY"] not in text


@pytest.mark.p2
def test_env_example_has_no_stale_keys() -> None:
    """AC-8: every key in the config template maps to a Settings field."""
    stale = sorted(dotenv_keys(ENV_EXAMPLE) - settings_env_names())

    assert stale == []


@pytest.mark.p1
def test_lowercase_dev_flag_picks_dev_file_like_settings_does(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    """File choice and `settings.dev` agree: env keys match case-insensitively."""
    config_files.write_home(config_values())
    config_files.write_repo(config_values(ANKI_PREFIX=DEV_PREFIX))

    settings = settings_loader(env={"language_lab_dev": "1"})

    assert (settings.dev, settings.anki_prefix) == (True, DEV_PREFIX)


@pytest.mark.p1
@pytest.mark.skipif(os.geteuid() == 0, reason="root can read a chmod 000 file")
def test_unreadable_config_is_a_config_error(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    path = config_files.write_home(config_values())
    path.chmod(0)
    try:
        with pytest.raises(ConfigError, match=f"cannot read config at {path}"):
            settings_loader()
    finally:
        path.chmod(0o600)


@pytest.mark.p1
@pytest.mark.parametrize("blank", ["", "   "])
def test_blank_public_host_is_none(
    config_files: ConfigFiles, settings_loader: SettingsLoader, blank: str
) -> None:
    """The config template ships LANGUAGE_LAB_PUBLIC_HOST= empty; that means "not set"."""
    config_files.write_home(config_values(LANGUAGE_LAB_PUBLIC_HOST=blank))

    assert settings_loader().public_host is None


# Create-from-template (first start without a config).


def _lines(text: str) -> set[str]:
    return set(text.splitlines())


@pytest.mark.p0
def test_render_config_places_the_given_values() -> None:
    values = {"AZURE_SPEECH_KEY": "azkey123", "AZURE_SPEECH_REGION": "westeurope"}

    lines = _lines(render_config(False, values))

    assert {"AZURE_SPEECH_KEY=azkey123", "AZURE_SPEECH_REGION=westeurope"} <= lines
    assert "OPENROUTER_API_KEY=" in lines
    assert f"ANKI_PREFIX={RELEASE_PREFIX}" in lines


@pytest.mark.p1
def test_render_config_keeps_every_other_template_line() -> None:
    template = ENV_EXAMPLE.read_text(encoding="utf-8")
    rendered = render_config(False, {"OPENROUTER_API_KEY": "sk-or-1"})

    assert rendered == template.replace("\nOPENROUTER_API_KEY=\n", "\nOPENROUTER_API_KEY=sk-or-1\n")


@pytest.mark.p0
def test_render_config_in_dev_mode_uses_the_dev_prefix() -> None:
    lines = _lines(render_config(True, {}))

    assert f"ANKI_PREFIX={DEV_PREFIX}" in lines
    assert f"ANKI_PREFIX={RELEASE_PREFIX}" not in lines


@pytest.mark.p1
def test_rendered_dev_config_loads_in_dev_mode(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    config_files.repo.write_text(render_config(True, {"AZURE_SPEECH_REGION": "westeurope"}))

    settings = settings_loader(env=DEV_ON)

    assert (settings.anki_prefix, settings.azure_speech_region) == (DEV_PREFIX, "westeurope")


@pytest.mark.p1
def test_render_config_rejects_unsafe_values_and_unknown_keys() -> None:
    with pytest.raises(ValueError, match="AZURE_SPEECH_KEY"):
        render_config(False, {"AZURE_SPEECH_KEY": "a b"})
    with pytest.raises(ValueError, match="NOT_A_KEY"):
        render_config(False, {"NOT_A_KEY": "x"})


@pytest.mark.p1
@pytest.mark.parametrize("value", ["a b", "a\tb", "a\nb", "'a'", '"a"', "a#b", "a\\b", "${HOME}"])
def test_unsafe_values_are_rejected(value: str) -> None:
    assert not is_safe_value(value)


@pytest.mark.p1
@pytest.mark.parametrize("value", ["", "westeurope", "sk-or-v1-0123abcdef", "a_b.c/d+e=f"])
def test_safe_values_are_accepted(value: str) -> None:
    assert is_safe_value(value)


@pytest.mark.p1
def test_necessary_keys_are_the_openrouter_key_only() -> None:
    """Azure is optional (2026-12-05): first start asks for the OpenRouter key alone."""
    assert NECESSARY_KEYS == (("OPENROUTER_API_KEY", True),)


@pytest.mark.p0
def test_speech_settings_default_to_openrouter_with_eleven_v4_voices(
    settings_factory: SettingsFactory,
) -> None:
    """Decided 2026-12-08: both languages speak through OpenRouter's eleven-v4 by default,
    English as jessica and French as alice.
    """
    settings = settings_factory()

    assert (
        settings.openrouter_tts_model,
        settings.tts_en_provider,
        settings.tts_en_voice,
        settings.tts_fr_provider,
        settings.tts_fr_voice,
    ) == (
        "elevenlabs/eleven-v4",
        "openrouter",
        "jessica",
        "openrouter",
        "alice",
    )
    assert settings.azure_configured is False


@pytest.mark.p0
def test_speech_settings_load_from_the_env(settings_factory: SettingsFactory) -> None:
    settings = settings_factory(
        env={
            "OPENROUTER_TTS_MODEL": "elevenlabs/eleven-v3",
            "TTS_EN_VOICE": "george",
            "TTS_FR_PROVIDER": "azure",
            "TTS_FR_VOICE": "fr-CA-SylvieNeural",
        }
    )

    assert (
        settings.openrouter_tts_model,
        settings.tts_en_provider,
        settings.tts_en_voice,
        settings.tts_fr_provider,
        settings.tts_fr_voice,
    ) == ("elevenlabs/eleven-v3", "openrouter", "george", "azure", "fr-CA-SylvieNeural")


@pytest.mark.p1
def test_a_blank_speech_setting_means_its_default(settings_factory: SettingsFactory) -> None:
    """The template's lines left empty keep the defaults instead of failing startup."""
    settings = settings_factory(
        env={"OPENROUTER_TTS_MODEL": "", "TTS_EN_PROVIDER": " ", "TTS_FR_VOICE": ""}
    )

    assert settings.openrouter_tts_model == "elevenlabs/eleven-v4"
    assert settings.tts_en_provider == "openrouter"
    assert settings.tts_fr_voice == "alice"


@pytest.mark.p0
@pytest.mark.parametrize(
    ("region", "configured"),
    [("westeurope", True), ("WestEurope", False), ("west europe", False), ("", False)],
)
def test_azure_counts_as_configured_only_with_a_host_name_region(
    settings_factory: SettingsFactory, region: str, configured: bool
) -> None:
    """The Azure adapter's own rule: a region it can put in a host name, else not configured."""
    settings = settings_factory(azure_speech_key="az-key", azure_speech_region=region)

    assert settings.azure_configured is configured


@pytest.mark.p0
def test_an_unknown_speech_provider_fails_naming_its_key(
    settings_factory: SettingsFactory,
) -> None:
    from pydantic import ValidationError

    from language_lab.settings import describe_errors

    with pytest.raises(ValidationError) as exc_info:
        settings_factory(env={"TTS_EN_PROVIDER": "foo"})

    [line] = describe_errors(exc_info.value)
    assert line.startswith("TTS_EN_PROVIDER:")
    assert "foo" not in line


@pytest.mark.p0
def test_create_config_creates_the_directory_and_a_0600_file(tmp_path: Path) -> None:
    path = tmp_path / "home" / ".config" / "language-lab" / ".env"

    create_config(path, "KEY=value\n")

    assert path.read_text(encoding="utf-8") == "KEY=value\n"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


@pytest.mark.p0
def test_create_config_never_touches_an_existing_file(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_bytes(b"")
    path.chmod(0o644)

    with pytest.raises(ConfigError, match=f"cannot create config at {path}"):
        create_config(path, "KEY=value\n")

    assert path.read_bytes() == b""
    assert stat.S_IMODE(path.stat().st_mode) == 0o644


@pytest.mark.p1
@pytest.mark.skipif(os.geteuid() == 0, reason="root can write a read-only directory")
def test_create_config_in_an_unwritable_directory_is_a_config_error(tmp_path: Path) -> None:
    parent = tmp_path / "locked"
    parent.mkdir()
    parent.chmod(0o500)
    path = parent / "language-lab" / ".env"
    try:
        with pytest.raises(ConfigError, match=f"cannot create config at {path}"):
            create_config(path, "KEY=value\n")
    finally:
        parent.chmod(0o700)
    assert not path.exists()


# The native language (plan native-language-setting): a code of NATIVE_LANGUAGES, ru by default.


@pytest.mark.p0
def test_the_native_language_list_is_the_twenty_supported_languages() -> None:
    from language_lab.domain.catalog import DEFAULT_NATIVE_LANGUAGE, NATIVE_LANGUAGES

    assert list(NATIVE_LANGUAGES) == [
        *("ru", "uk", "es", "pt", "it", "de", "pl", "nl", "cs", "tr"),
        *("ar", "hi", "bn", "id", "vi", "th", "zh", "ja", "ko", "sw"),
    ]
    assert NATIVE_LANGUAGES["uk"] == "Ukrainian"
    assert NATIVE_LANGUAGES["zh"] == "Chinese (Simplified)"
    assert "en" not in NATIVE_LANGUAGES
    assert "fr" not in NATIVE_LANGUAGES
    assert DEFAULT_NATIVE_LANGUAGE == "ru"


@pytest.mark.p0
def test_a_config_without_native_language_is_russian(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    """An `.env` written before the key existed keeps working as Russian."""
    config_files.write_home({"OPENROUTER_API_KEY": "sk-or-1"})

    assert settings_loader().native_language == "ru"


@pytest.mark.p1
@pytest.mark.parametrize("blank", ["", "   "])
def test_a_blank_native_language_is_russian(settings_factory: SettingsFactory, blank: str) -> None:
    assert settings_factory(env={"NATIVE_LANGUAGE": blank}).native_language == "ru"


@pytest.mark.p1
@pytest.mark.parametrize("code", ["uk", "ja", "sw"])
def test_a_listed_native_language_is_kept(settings_factory: SettingsFactory, code: str) -> None:
    assert settings_factory(env={"NATIVE_LANGUAGE": code}).native_language == code


@pytest.mark.p0
@pytest.mark.parametrize("code", ["en", "fr", "xx", "Ukrainian", "UK"])
def test_an_unlisted_native_language_is_refused_without_echoing_it(
    config_files: ConfigFiles, settings_loader: SettingsLoader, code: str
) -> None:
    from pydantic import ValidationError

    from language_lab.domain.catalog import NATIVE_LANGUAGES
    from language_lab.settings import describe_errors

    config_files.write_home(config_values(NATIVE_LANGUAGE=code))

    with pytest.raises(ValidationError) as caught:
        settings_loader()
    # The message lists the codes, never the value given (R-06)
    assert describe_errors(caught.value) == [
        f"NATIVE_LANGUAGE: must be one of {', '.join(NATIVE_LANGUAGES)}"
    ]


@pytest.mark.p1
def test_the_process_env_overrides_the_files_native_language(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    config_files.write_home(config_values(NATIVE_LANGUAGE="uk"))

    assert settings_loader(env={"NATIVE_LANGUAGE": "pl"}).native_language == "pl"


# Card fronts (plan produce-write-card-front): CARD_FRONT_EN/FR, `translation` by default.


@pytest.mark.p0
def test_a_config_without_card_fronts_is_translation_for_both_languages(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    from language_lab.domain.catalog import CardFront, Language

    config_files.write_home({"OPENROUTER_API_KEY": "sk-or-1"})

    assert settings_loader().card_fronts == {
        Language.EN: CardFront.TRANSLATION,
        Language.FR: CardFront.TRANSLATION,
    }


@pytest.mark.p1
@pytest.mark.parametrize("blank", ["", "   "])
def test_a_blank_card_front_is_translation(settings_factory: SettingsFactory, blank: str) -> None:
    settings = settings_factory(env={"CARD_FRONT_EN": blank, "CARD_FRONT_FR": blank})

    assert (settings.card_front_en, settings.card_front_fr) == ("translation", "translation")


@pytest.mark.p0
def test_each_language_has_its_own_card_front(settings_factory: SettingsFactory) -> None:
    from language_lab.domain.catalog import CardFront, Language

    settings = settings_factory(env={"CARD_FRONT_FR": "explanation"})

    assert settings.card_fronts == {
        Language.EN: CardFront.TRANSLATION,
        Language.FR: CardFront.EXPLANATION,
    }


@pytest.mark.p0
@pytest.mark.parametrize("value", ["foo", "Explanation", "hint"])
def test_an_unknown_card_front_is_refused_naming_its_key(
    config_files: ConfigFiles, settings_loader: SettingsLoader, value: str
) -> None:
    from pydantic import ValidationError

    from language_lab.settings import describe_errors

    config_files.write_home(config_values(CARD_FRONT_FR=value))

    with pytest.raises(ValidationError) as caught:
        settings_loader()
    # Names the two values, never the one given (R-06)
    assert describe_errors(caught.value) == [
        "CARD_FRONT_FR: Input should be 'translation' or 'explanation'"
    ]


@pytest.mark.p1
def test_the_process_env_overrides_the_files_card_front(
    config_files: ConfigFiles, settings_loader: SettingsLoader
) -> None:
    config_files.write_home(config_values(CARD_FRONT_EN="explanation"))

    assert settings_loader(env={"CARD_FRONT_EN": "translation"}).card_front_en == "translation"
