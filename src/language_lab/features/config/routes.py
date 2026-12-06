"""Configuration's HTTP routes, under /api/config."""

from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel

from language_lab.domain.catalog import Language
from language_lab.features.config.service import (
    ConfigService,
    ConfigView,
    UpdateResult,
    VoicesView,
)
from language_lab.settings import TtsProvider


class UpdateRequest(BaseModel):
    values: dict[str, str]  # env key -> new value; a blank secret keeps the current one


def config_router(service: ConfigService) -> APIRouter:
    router = APIRouter(prefix="/api/config")

    @router.get("")
    async def read() -> ConfigView:
        return service.read()

    @router.put("")
    async def update(body: UpdateRequest) -> UpdateResult:
        return service.update(body.values)

    @router.get("/voices")
    async def voices(
        provider: TtsProvider,
        language: Language,
        model: Annotated[str, Query(max_length=200)] = "",
    ) -> VoicesView:
        """The voices `provider` offers `language`, for the voice dropdowns. `model` is the
        OpenRouter speech model the form shows (saved or not); credentials come from the saved
        config, never from the request.
        """
        return await service.voices(provider, language, model)

    return router
