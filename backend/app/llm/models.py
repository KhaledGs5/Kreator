"""Which free models Kreator may use, per agent role.

All providers here speak the OpenAI chat-completions format, so one client covers them.
Order matters: the router tries models in list order (rotating the starting point
between calls so parallel agents spread across each model's own rate limit).
"""

from dataclasses import dataclass, field

from app.core.config import settings


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str

    @property
    def api_key(self) -> str:
        return getattr(settings, f"{self.name}_api_key", "")


PROVIDERS: dict[str, Provider] = {
    p.name: p
    for p in [
        Provider("groq", "https://api.groq.com/openai/v1"),
        Provider("gemini", "https://generativelanguage.googleapis.com/v1beta/openai"),
        Provider("openrouter", "https://openrouter.ai/api/v1"),
    ]
}


@dataclass(frozen=True)
class ModelSpec:
    provider: str
    model: str
    # Extra request parameters this model needs (e.g. reasoning effort).
    params: dict = field(default_factory=dict, hash=False, compare=False)

    @property
    def key(self) -> str:
        return f"{self.provider}/{self.model}"


GPT_OSS_120B = ModelSpec("groq", "openai/gpt-oss-120b", {"reasoning_effort": "medium"})
GPT_OSS_20B = ModelSpec("groq", "openai/gpt-oss-20b", {"reasoning_effort": "low"})
QWEN_27B = ModelSpec("groq", "qwen/qwen3.8-27b")
GEMINI_FLASH = ModelSpec("gemini", "gemini-flash-latest")
GEMINI_FLASH_LITE = ModelSpec("gemini", "gemini-flash-lite-latest")

# Roles whose calls run in parallel: rotate the starting model to spread rate limits.
# Other roles always start with their best model.
ROTATING_ROLES = {"fast", "art"}

ROLE_MODELS: dict[str, list[ModelSpec]] = {
    # Small, fast models for narrow, well-specified jobs (one GDD section each).
    "fast": [GPT_OSS_20B, QWEN_27B, GPT_OSS_120B, GEMINI_FLASH_LITE],
    # Stronger models for work that needs the whole picture (concept, review).
    "reasoning": [GPT_OSS_120B, QWEN_27B, GEMINI_FLASH, GEMINI_FLASH_LITE],
    # Drawing SVG: the stronger models first; parallel artists rotate across them.
    "art": [GPT_OSS_120B, QWEN_27B, GEMINI_FLASH_LITE, GPT_OSS_20B],
    # Looking at images (the art critic). Only Gemini's free tier takes images.
    "vision": [GEMINI_FLASH_LITE, GEMINI_FLASH],
}
