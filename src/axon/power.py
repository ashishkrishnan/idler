from __future__ import annotations

import asyncio

import httpx

from . import wol
from .config import Shutdown, Wake


class Power:
    def __init__(self, client: httpx.AsyncClient):
        self._client = client

    async def wake(self, wake: Wake) -> None:
        if wake.mac:
            await asyncio.to_thread(wol.send, wake.mac, wake.broadcast, wake.port)
        if wake.url:
            response = await self._client.post(wake.url, params=wake.params, timeout=5)
            response.raise_for_status()

    async def sleep(self, shutdown: Shutdown) -> None:
        if shutdown.via == "url":
            response = await self._client.post(shutdown.url, timeout=5)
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
