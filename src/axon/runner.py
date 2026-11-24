from __future__ import annotations

import base64
import json
from typing import Any

import httpx

from .config import JobSpec, Node

MAX_IMAGE_BYTES = 20 * 1024 * 1024
_RETRY_STATUS = {408, 409, 425, 429}


class Retryable(Exception):
    pass


class Fatal(Exception):
    pass


def _check(response: httpx.Response, what: str) -> None:
    if response.status_code < 400:
        return
    detail = f"{what} returned {response.status_code}: {response.text[:300]}"
    if response.status_code >= 500 or response.status_code in _RETRY_STATUS:
        raise Retryable(detail)
    raise Fatal(detail)


async def _image(client: httpx.AsyncClient, spec: JobSpec) -> str | None:
    if spec.image:
        return spec.image if spec.image.startswith("data:") else f"data:image/jpeg;base64,{spec.image}"
    if not spec.image_url:
        return None
    try:
        response = await client.get(spec.image_url, timeout=30, follow_redirects=True)
    except httpx.HTTPError as exc:
        raise Retryable(f"image download failed: {exc!r}") from exc
    _check(response, "image download")
    if len(response.content) > MAX_IMAGE_BYTES:
        raise Fatal("image is larger than 20 MB")
    mime = response.headers.get("content-type", "image/jpeg").split(";")[0].strip() or "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(response.content).decode()}"


async def build_body(client: httpx.AsyncClient, spec: JobSpec, model: str) -> dict[str, Any]:
    if spec.request is not None:
        body = dict(spec.request)
    else:
        messages = list(spec.messages or [])
        if not messages:
            if spec.system:
                messages.append({"role": "system", "content": spec.system})
            image = await _image(client, spec)
            if image:
                content: Any = [
                    {"type": "text", "text": spec.prompt or ""},
                    {"type": "image_url", "image_url": {"url": image}},
                ]
            else:
                content = spec.prompt or ""
            messages.append({"role": "user", "content": content})
        body = {"messages": messages}
    body["model"] = model
    body["stream"] = False
    return body


def _text(payload: dict[str, Any]) -> str:
    try:
        content = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return ""
    if content is None:
        return ""
    return content if isinstance(content, str) else json.dumps(content)


async def execute(client: httpx.AsyncClient, node: Node, model: str, spec: JobSpec) -> tuple[str, dict[str, Any]]:
    body = await build_body(client, spec, model)
    headers = {"Authorization": f"Bearer {node.api_key}"} if node.api_key else {}
    try:
        response = await client.post(
            f"{node.endpoint}/chat/completions",
            json=body,
            headers=headers,
            timeout=httpx.Timeout(node.timeout, connect=10),
        )
    except httpx.HTTPError as exc:
        raise Retryable(f"request failed: {exc!r}") from exc
    _check(response, "endpoint")
    try:
        payload = response.json()
    except ValueError as exc:
        raise Retryable("endpoint returned invalid JSON") from exc
    return _text(payload), payload
