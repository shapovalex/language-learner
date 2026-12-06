"""The per-language Tts dispatcher (optional Azure, 2026-12-05): each Language's locales go to
its configured provider, built once and shared.
"""

import pytest

from language_lab.domain.catalog import Language
from language_lab.domain.errors import AppError, ErrorCode
from language_lab.features.audio.dispatch import LanguageTts
from tests.fakes.speech import FakeTts
from tests.support.aio import run, settle
from tests.support.audio import EN_VOICE, FR_VOICE


@pytest.mark.p0
def test_each_language_goes_to_its_own_provider() -> None:
    openrouter, azure = FakeTts(), FakeTts()
    tts = LanguageTts({Language.EN: openrouter, Language.FR: azure})

    english = run(tts.voices(("en-US",)))
    french = run(tts.voices(("fr-CA", "fr-FR")))
    run(tts.synthesize("fr-CA", FR_VOICE, "bonjour"))
    run(tts.synthesize("en-US", EN_VOICE, "hello"))

    assert [v.locale for v in english] == ["en-US"]
    assert [v.locale for v in french] == ["fr-CA", "fr-FR"]
    assert openrouter.voice_requests == [("en-US",)]
    assert azure.voice_requests == [("fr-CA", "fr-FR")]  # one read for the whole Language
    assert openrouter.requests == [("en-US", EN_VOICE, "hello")]
    assert azure.requests == [("fr-CA", FR_VOICE, "bonjour")]


@pytest.mark.p1
@pytest.mark.parametrize("locale", ["de-DE", "fr-FR"])
def test_a_locale_with_no_provider_is_tts_failed(locale: str) -> None:
    tts = LanguageTts({Language.EN: FakeTts()})

    outcome = settle(tts.synthesize(locale, "any", "text"))

    assert isinstance(outcome, AppError)
    assert outcome.code is ErrorCode.TTS_FAILED
