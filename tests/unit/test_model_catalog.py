"""Default model lists (2026-12-05): the curated text and speech models the Setup screen offers."""

import pytest

from language_lab.model_catalog import SPEECH_MODELS, TAGS, TEXT_MODELS
from language_lab.settings import DEFAULT_EN_VOICE, DEFAULT_FR_VOICE, DEFAULT_TTS_MODEL

pytestmark = [pytest.mark.p1]


@pytest.mark.parametrize("models", [TEXT_MODELS, SPEECH_MODELS], ids=["text", "speech"])
def test_ids_are_unique_and_tagged(models: tuple) -> None:
    ids = [model.id for model in models]

    assert len(ids) == len(set(ids))
    assert all(model.tag in TAGS for model in models)
    assert {model.tag for model in models} == set(TAGS)  # at least one per tag
    assert all("/" in model.id and model.lab and model.note for model in models)


def test_text_models_include_opus_as_the_quality_pick() -> None:
    opus = next(model for model in TEXT_MODELS if model.id == "anthropic/claude-opus-5.5")

    assert (opus.tag, opus.label) == ("quality", "claude-opus-5.5 (quality)")


def test_haiku_is_labelled_for_speed() -> None:
    labels = [model.label for model in TEXT_MODELS]

    assert "claude-haiku-5.5 (speed)" in labels


def test_default_speech_model_is_first_with_the_default_voices() -> None:
    default = SPEECH_MODELS[0]

    assert (default.id, default.en_voice, default.fr_voice) == (
        DEFAULT_TTS_MODEL,
        DEFAULT_EN_VOICE,
        DEFAULT_FR_VOICE,
    )


def test_no_gemini_speech_model() -> None:
    """Gemini's speech models return PCM or WAV only; the app stores MP3."""
    assert not [model.id for model in SPEECH_MODELS if "gemini" in model.id]


def test_every_speech_model_has_both_voices() -> None:
    assert all(model.en_voice and model.fr_voice for model in SPEECH_MODELS)
