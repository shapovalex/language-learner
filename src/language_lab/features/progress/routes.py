"""Progress's HTTP route: `GET /api/progress` → `{"languages": [...]}`, one entry per Language
(`LanguageProgress.wire()`): its Item total, Items per stage, cards per Exercise and state, and
the same per Category.
"""

from typing import Any, TypedDict

from fastapi import APIRouter

from language_lab.features.progress.service import ProgressService


class ProgressBody(TypedDict):
    languages: list[dict[str, Any]]


def progress_router(service: ProgressService) -> APIRouter:
    router = APIRouter(prefix="/api/progress")

    @router.get("")
    async def progress() -> ProgressBody:
        return {"languages": [p.wire() for p in await service.report()]}

    return router
