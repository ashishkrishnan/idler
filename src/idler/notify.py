from __future__ import annotations

import logging
from typing import Any

import httpx

log = logging.getLogger("idler")


class Notifier:
    def __init__(self, client: httpx.AsyncClient, webhook: str | None = None):
        self._client = client
        self._webhook = webhook

    async def alert(self, text: str) -> None:
        log.warning(text)
        if self._webhook:
            await self._post(self._webhook, {"text": f"Idler: {text}"})

    async def callback(self, url: str, job: dict[str, Any]) -> None:
        await self._post(url, job)

    async def _post(self, url: str, payload: dict[str, Any]) -> None:
        try:
            await self._client.post(url, json=payload, timeout=10)
        except httpx.HTTPError as exc:
            log.warning("notification to %s failed: %r", url, exc)
