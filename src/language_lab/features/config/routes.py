"""Configuration's HTTP routes, under /api/config."""

from fastapi import APIRouter
from pydantic import BaseModel

from language_lab.features.config.service import ConfigService, ConfigView, UpdateResult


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

    return router
