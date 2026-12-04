"""The candidate picker: OpenRouter's public model list, kept to models with structured outputs,
since the app's every request is a strict JSON Schema (AD-11). Needs no key.
"""

from typing import Any

import httpx
from pydantic import BaseModel

MODELS_URL = "https://openrouter.ai/api/v1/models"
STRUCTURED_OUTPUTS = "structured_outputs"
TIMEOUT_S = 30.0


class ModelInfo(BaseModel):
    id: str
    name: str
    context_length: int | None = None
    prompt_price: str | None = None  # USD per input token, as OpenRouter writes it
    completion_price: str | None = None  # USD per output token


def parse_models(body: Any) -> list[ModelInfo]:
    """The structured-output models in a `GET /api/v1/models` body, by id."""
    found = []
    for raw in body.get("data", []) if isinstance(body, dict) else []:
        if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
            continue
        if STRUCTURED_OUTPUTS not in (raw.get("supported_parameters") or []):
            continue
        pricing = raw.get("pricing") or {}
        found.append(
            ModelInfo(
                id=raw["id"],
                name=str(raw.get("name") or raw["id"]),
                context_length=raw.get("context_length"),
                prompt_price=pricing.get("prompt"),
                completion_price=pricing.get("completion"),
            )
        )
    return sorted(found, key=lambda m: m.id)


async def fetch_models(transport: httpx.AsyncBaseTransport | None = None) -> list[ModelInfo]:
    """Raises `httpx.HTTPError` or `ValueError` when OpenRouter can't be read."""
    async with httpx.AsyncClient(transport=transport, timeout=TIMEOUT_S) as http:
        response = await http.get(MODELS_URL)
        response.raise_for_status()
        return parse_models(response.json())
