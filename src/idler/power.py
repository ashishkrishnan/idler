from __future__ import annotations

import asyncio

import httpx

from . import wol
from .config import Shutdown, Wake

_HOOK_REPLIES = {409: "already_on", 429: "busy"}


class Power:
    def __init__(self, client: httpx.AsyncClient):
        self._client = client

    async def wake(self, wake: Wake) -> str:
        if wake.mac:
            await asyncio.to_thread(wol.send, wake.mac, wake.broadcast, wake.port)
        if not wake.url:
            return "sent"
        response = await self._client.post(wake.url, params=wake.params, headers=wake.headers, timeout=5)
        if response.status_code in _HOOK_REPLIES:
            return _HOOK_REPLIES[response.status_code]
        response.raise_for_status()
        return "sent"

    async def target_power(self, wake: Wake) -> str | None:
        try:
            response = await self._client.get(wake.status_url, headers=wake.headers, timeout=4)
            if response.status_code != 200:
                return None
            power = response.json()["target"]["power"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return None
        return power if power in ("on", "off") else None

    async def restart(self, wake: Wake) -> str:
        response = await self._client.post(wake.restart_url, params=wake.params, headers=wake.headers, timeout=5)
        if response.status_code in _HOOK_REPLIES:
            return _HOOK_REPLIES[response.status_code]
        response.raise_for_status()
        return "sent"

    async def sleep(self, shutdown: Shutdown) -> None:
        if shutdown.via == "url":
            response = await self._client.post(shutdown.url, params=shutdown.params, headers=shutdown.headers, timeout=5)
            if response.status_code not in _HOOK_REPLIES:
                response.raise_for_status()
        elif shutdown.via == "command":
            process = await asyncio.create_subprocess_exec(
                *shutdown.command,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await asyncio.wait_for(process.communicate(), 30)
            if process.returncode:
                raise RuntimeError(f"shutdown command exited {process.returncode}: {stderr.decode()[:200]}")
