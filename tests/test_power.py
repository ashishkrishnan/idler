import httpx
import pytest

from axon.config import Shutdown, Wake
from axon.power import Power


def power(status, seen=None):
    def handler(request):
        if seen is not None:
            seen.append(str(request.url))
        return httpx.Response(status)

    return Power(httpx.AsyncClient(transport=httpx.MockTransport(handler)))


@pytest.mark.parametrize("status,reply", [(200, "sent"), (409, "already_on"), (429, "busy")])
async def test_wake_hook_replies(status, reply):
    seen = []
    wake = Wake(url="http://plug/wake", params={"os": "ubuntu"})
    assert await power(status, seen).wake(wake) == reply
    assert seen == ["http://plug/wake?os=ubuntu"]


async def test_hooks_send_headers_and_params():
    seen = []

    def handler(request):
        seen.append((str(request.url), request.headers.get("authorization")))
        return httpx.Response(200)

    hooks = Power(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    headers = {"Authorization": "Bearer t"}
    await hooks.wake(Wake(url="http://plug/wake", headers=headers))
    await hooks.sleep(Shutdown(via="url", url="http://plug/shutdown", params={"force": "true"}, headers=headers))
    assert seen == [("http://plug/wake", "Bearer t"), ("http://plug/shutdown?force=true", "Bearer t")]


async def test_wake_hook_error_raises():
    with pytest.raises(httpx.HTTPStatusError):
        await power(503).wake(Wake(url="http://plug/wake"))


@pytest.mark.parametrize("status", [200, 409, 429])
async def test_sleep_hook_accepts_nothing_to_do(status):
    await power(status).sleep(Shutdown(via="url", url="http://plug/shutdown"))


async def test_sleep_hook_error_raises():
    with pytest.raises(httpx.HTTPStatusError):
        await power(500).sleep(Shutdown(via="url", url="http://plug/shutdown"))
