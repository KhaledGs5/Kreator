"""Routes structured-output requests across free LLM providers.

Free tiers fail often (rate limits, "high demand" 503s), so every call can move to
another model: a failing model is put on cooldown and the next one is tried.
Replies are validated against a Pydantic schema; invalid JSON is sent back to the
same model once with the validation error so it can repair it.
"""

import asyncio
import base64
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Generic, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.llm.json_utils import extract_json, list_length_rules, schema_skeleton, short_validation_error
from app.llm.models import PROVIDERS, ROLE_MODELS, ROTATING_ROLES, ModelSpec

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

MAX_WAIT_SECONDS = 30
# After this many invalid replies from one model, the rest of the call uses other models.
MAX_REPAIRS_PER_MODEL = 2


class LLMUnavailableError(Exception):
    """No provider has an API key configured."""


class LLMError(Exception):
    """Every attempt failed."""


class _ProviderFailure(Exception):
    def __init__(self, message: str, cooldown: float):
        super().__init__(message)
        self.cooldown = cooldown


@dataclass
class LLMResult(Generic[T]):
    value: T
    provider: str
    model: str
    attempts: int
    tokens: int


class ModelRouter:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport  # injectable for tests
        self._cooldown_until: dict[str, float] = {}
        self._turn: dict[str, int] = {}

    def models_for(self, role: str) -> list[ModelSpec]:
        return [m for m in ROLE_MODELS[role] if PROVIDERS[m.provider].api_key]

    def is_configured(self) -> bool:
        return any(self.models_for(role) for role in ROLE_MODELS)

    async def complete_json(
        self,
        role: str,
        system: str,
        user: str,
        schema: type[T],
        *,
        max_attempts: int = 6,
        temperature: float = 0.7,
        check: Callable[[T], str | None] | None = None,
        images: list[bytes] | None = None,
    ) -> LLMResult[T]:
        """Get a reply that validates against `schema` and passes `check`.

        `check` adds rules a schema can't express (e.g. "enemy ids must exist in the
        roster"); it returns an error message, or None when the value is acceptable.
        """
        models = self.models_for(role)
        if not models:
            raise LLMUnavailableError("No LLM provider API key is configured.")
        order = self._rotate(role, models)

        instructions = f"{user}\n\nRespond with one JSON object in exactly this shape:\n"
        instructions += json.dumps(schema_skeleton(schema), indent=2)
        rules = list_length_rules(schema)
        if rules:
            instructions += "\n\nList lengths (required):\n" + "\n".join(f"- {r}" for r in rules)
        user_content: str | list[dict] = instructions
        if images:
            # OpenAI-style multimodal message: the text, then each picture as a data URL.
            user_content = [{"type": "text", "text": instructions}] + [
                {"type": "image_url", "image_url": {"url": _data_url(image)}} for image in images
            ]
        base = [
            {"role": "system", "content": system},
            {"role": "user", "content": user_content},
        ]
        messages = base
        attempts = tokens = 0
        errors: list[str] = []
        invalid_replies: dict[str, int] = {}

        async with httpx.AsyncClient(timeout=120, transport=self._transport) as client:
            while attempts < max_attempts:
                # A model that keeps producing invalid output is dropped for this call.
                candidates = [m for m in order if invalid_replies.get(m.key, 0) < MAX_REPAIRS_PER_MODEL]
                if not candidates:
                    break
                spec = self._first_available(candidates)
                if spec is None:
                    await asyncio.sleep(self._seconds_until_free(candidates))
                    continue

                attempts += 1
                try:
                    content, used = await self._call(client, spec, messages, temperature)
                    tokens += used
                except _ProviderFailure as failure:
                    logger.warning("%s failed: %s", spec.key, failure)
                    errors.append(f"{spec.key}: {failure}")
                    self._cooldown_until[spec.key] = time.monotonic() + failure.cooldown
                    messages = base
                    continue

                try:
                    value = schema.model_validate(json.loads(extract_json(content)))
                    problem = check(value) if check else None
                    if problem:
                        raise ValueError(problem)
                except (ValueError, ValidationError) as error:
                    detail = short_validation_error(error)
                    logger.warning("%s returned invalid output: %s", spec.key, detail)
                    errors.append(f"{spec.key}: invalid output")
                    invalid_replies[spec.key] = invalid_replies.get(spec.key, 0) + 1
                    messages = base + [
                        {"role": "assistant", "content": content[:6000]},
                        {
                            "role": "user",
                            "content": f"That reply was not valid: {detail}\nReturn the corrected JSON object only.",
                        },
                    ]
                    continue

                return LLMResult(value, spec.provider, spec.model, attempts, tokens)

        raise LLMError("All model attempts failed. " + "; ".join(errors[-3:]))

    def _rotate(self, role: str, models: list[ModelSpec]) -> list[ModelSpec]:
        if role not in ROTATING_ROLES:
            return models
        start = self._turn.get(role, 0) % len(models)
        self._turn[role] = start + 1
        return models[start:] + models[:start]

    def _first_available(self, order: list[ModelSpec]) -> ModelSpec | None:
        now = time.monotonic()
        return next((m for m in order if self._cooldown_until.get(m.key, 0) <= now), None)

    def _seconds_until_free(self, order: list[ModelSpec]) -> float:
        now = time.monotonic()
        soonest = min(self._cooldown_until.get(m.key, 0) for m in order)
        return min(max(soonest - now, 1), MAX_WAIT_SECONDS)

    async def _call(
        self, client: httpx.AsyncClient, spec: ModelSpec, messages: list[dict], temperature: float
    ) -> tuple[str, int]:
        provider = PROVIDERS[spec.provider]
        try:
            response = await client.post(
                f"{provider.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {provider.api_key}"},
                json={
                    "model": spec.model,
                    "messages": messages,
                    "response_format": {"type": "json_object"},
                    "temperature": temperature,
                    "max_tokens": 6000,
                    **spec.params,
                },
            )
        except httpx.HTTPError as error:
            raise _ProviderFailure(f"network error: {error.__class__.__name__}", 10) from error

        status = response.status_code
        if status == 429:
            raise _ProviderFailure("rate limited", _retry_after(response, default=20))
        if status in (401, 403):
            raise _ProviderFailure(f"HTTP {status} (check the API key)", 600)
        if status >= 500:
            raise _ProviderFailure(f"HTTP {status}", 20)
        if status >= 400:
            # e.g. Groq rejects replies that fail its own JSON check; try another model.
            raise _ProviderFailure(f"HTTP {status}: {response.text[:160]}", 5)

        data = response.json()
        content = (data["choices"][0]["message"].get("content") or "").strip()
        if not content:
            raise _ProviderFailure("empty reply", 5)
        return content, data.get("usage", {}).get("total_tokens", 0)


def _data_url(image: bytes) -> str:
    kind = "image/png" if image.startswith(b"\x89PNG") else "image/jpeg"
    return f"data:{kind};base64,{base64.b64encode(image).decode()}"


def _retry_after(response: httpx.Response, default: float) -> float:
    try:
        return min(float(response.headers.get("retry-after", default)), 120)
    except ValueError:
        return default


router = ModelRouter()
