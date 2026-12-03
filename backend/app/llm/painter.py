"""Image generation for painted art: Cloudflare Workers AI running FLUX.1 schnell (Apache-2.0, free tier).

The free tier gives 10,000 "neurons" a day; one 1024x1024 image at 4 steps costs about 58, so a full art
pack (about 50 assets, plus redraws) fits several times a day. When the daily allocation is used up the
painter says so (PainterUnavailable) and the art team falls back to drawing SVG.
"""

import asyncio
import base64
import logging
import time

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

MODEL = "@cf/black-forest-labs/flux-1-schnell"
STEPS = 4  # schnell is distilled for 1-4 steps; more costs neurons without much gain
PARALLEL = 4
NEURONS_PER_IMAGE = 4 * 4.8 + STEPS * 9.6  # 4 tiles of 512x512 + steps (Cloudflare's published rates)


class PainterUnavailable(Exception):
    """Not configured, or the daily free allocation is used up."""


class PaintError(Exception):
    """One image failed (bad prompt, server error); others may still work."""


class PromptBlocked(PaintError):
    """The image model's safety filter refused the prompt (often a false alarm on words like blood or wounds)."""


class Painter:
    def __init__(self) -> None:
        self._limit = asyncio.Semaphore(PARALLEL)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._exhausted_until = 0.0
        self.images_today = 0

    def configured(self) -> bool:
        return bool(settings.cloudflare_account_id and settings.cloudflare_api_token)

    def enabled(self) -> bool:
        """Should the art team paint (rather than draw SVG)?"""
        mode = settings.art_mode.lower()
        return mode != "vector" and self.configured() and time.time() >= self._exhausted_until

    def _semaphore(self) -> asyncio.Semaphore:
        # Each background run has its own event loop; a semaphore belongs to one loop.
        loop = asyncio.get_running_loop()
        if loop is not self._loop:
            self._loop, self._limit = loop, asyncio.Semaphore(PARALLEL)
        return self._limit

    async def paint(self, prompt: str) -> bytes:
        """One 1024x1024 JPEG for `prompt`."""
        if not self.enabled():
            raise PainterUnavailable("Painting isn't available (no Cloudflare key, or today's free images are used up).")
        url = f"https://api.cloudflare.com/client/v4/accounts/{settings.cloudflare_account_id}/ai/run/{MODEL}"
        headers = {"Authorization": f"Bearer {settings.cloudflare_api_token}"}
        async with self._semaphore():
            for attempt in range(4):
                try:
                    async with httpx.AsyncClient(timeout=90) as client:
                        response = await client.post(url, headers=headers, json={"prompt": prompt[:2000], "steps": STEPS})
                except httpx.HTTPError as error:
                    if attempt == 3:
                        raise PaintError(f"Image service unreachable: {error}") from error
                    await asyncio.sleep(2 + attempt * 3)
                    continue
                if response.status_code == 200:
                    self.images_today += 1
                    return base64.b64decode(response.json()["result"]["image"])
                text = response.text[:400]
                if _out_of_quota(response):
                    # Free allocation resets at 00:00 UTC; try again in an hour in case of a short limit.
                    self._exhausted_until = time.time() + 3600
                    raise PainterUnavailable(f"Today's free images are used up: {text}")
                if _blocked(response):
                    raise PromptBlocked(f"The image model's safety filter refused this prompt: {text}")
                if response.status_code == 429 or response.status_code >= 500:
                    await asyncio.sleep(3 + attempt * 5)
                    continue
                raise PaintError(f"Image request failed ({response.status_code}): {text}")
            raise PaintError("Image service kept failing.")


def _codes(response: httpx.Response) -> set:
    try:
        return {e.get("code") for e in response.json().get("errors", [])}
    except ValueError:
        return set()


def _blocked(response: httpx.Response) -> bool:
    return 8007 in _codes(response) or "nsfw" in response.text.lower()


def _out_of_quota(response: httpx.Response) -> bool:
    text = response.text.lower()
    return 4006 in _codes(response) or "neurons" in text or "free allocation" in text


painter = Painter()
