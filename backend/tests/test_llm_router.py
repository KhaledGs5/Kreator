import asyncio
import json

import httpx
import pytest
from pydantic import BaseModel, Field

from app.core.config import settings
from app.llm.json_utils import extract_json, schema_skeleton
from app.llm.router import LLMError, ModelRouter


class Pitch(BaseModel):
    title: str
    mechanics: list[str]


def reply(content: str) -> httpx.Response:
    return httpx.Response(
        200, json={"choices": [{"message": {"content": content}}], "usage": {"total_tokens": 42}}
    )


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    monkeypatch.setattr(settings, "groq_api_key", "test-groq")
    monkeypatch.setattr(settings, "gemini_api_key", "test-gemini")


def run(router: ModelRouter, **kwargs):
    return asyncio.run(router.complete_json("fast", "system", "user", Pitch, **kwargs))


def test_falls_back_to_next_model_when_rate_limited():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content)["model"]
        seen.append(model)
        if len(seen) == 1:
            return httpx.Response(429, headers={"retry-after": "60"})
        return reply('{"title": "Last Light", "mechanics": ["build"]}')

    result = run(ModelRouter(transport=httpx.MockTransport(handler)))
    assert result.value.title == "Last Light"
    assert result.attempts == 2
    assert seen[0] != seen[1]
    assert result.model == seen[1]


def test_repairs_invalid_json_with_feedback():
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        if len(bodies) == 1:
            return reply('{"title": "Missing mechanics"}')
        return reply('```json\n{"title": "Fixed", "mechanics": ["a"]}\n```')

    result = run(ModelRouter(transport=httpx.MockTransport(handler)))
    assert result.value.title == "Fixed"
    assert result.tokens == 84
    # The repair request includes the bad reply and the validation error.
    repair = bodies[1]["messages"]
    assert repair[-2]["role"] == "assistant"
    assert "mechanics" in repair[-1]["content"]


def test_switches_model_after_repeated_invalid_replies():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content)["model"]
        seen.append(model)
        if model == seen[0]:
            return reply('{"title": "still wrong"}')
        return reply('{"title": "Other model", "mechanics": ["a"]}')

    result = run(ModelRouter(transport=httpx.MockTransport(handler)))
    assert result.value.title == "Other model"
    assert seen[0] == seen[1] != seen[2]


def test_prompt_states_list_lengths():
    class Limited(BaseModel):
        pillars: list[str] = Field(min_length=3, max_length=5)

    def handler(request: httpx.Request) -> httpx.Response:
        prompt = json.loads(request.content)["messages"][1]["content"]
        assert "pillars: 3 to 5 items" in prompt
        return reply('{"pillars": ["a", "b", "c"]}')

    router = ModelRouter(transport=httpx.MockTransport(handler))
    asyncio.run(router.complete_json("fast", "s", "u", Limited))


def test_gives_up_after_max_attempts():
    def handler(request: httpx.Request) -> httpx.Response:
        return reply("not json at all")

    with pytest.raises(LLMError):
        run(ModelRouter(transport=httpx.MockTransport(handler)), max_attempts=3)


def test_skips_providers_without_keys(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "")
    router = ModelRouter()
    assert all(m.provider == "groq" for m in router.models_for("fast"))


def test_extract_json_strips_thinking_and_fences():
    text = '<think>hmm {"no": 1}</think>\nHere you go:\n```json\n{"a": 1}\n```'
    assert json.loads(extract_json(text)) == {"a": 1}


def test_schema_skeleton_is_compact():
    assert schema_skeleton(Pitch) == {"title": "string", "mechanics": ["string"]}
