from __future__ import annotations

import base64
import binascii
import json
import posixpath
from typing import Any
from urllib.parse import urlsplit

import httpx

from .config import JobSpec, Node

MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_AUDIO_BYTES = 200 * 1024 * 1024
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


async def _download(client: httpx.AsyncClient, url: str, limit: int, what: str) -> tuple[bytes, str | None]:
    try:
        response = await client.get(url, timeout=60, follow_redirects=True)
    except httpx.HTTPError as exc:
        raise Retryable(f"{what} download failed: {exc!r}") from exc
    _check(response, f"{what} download")
    if len(response.content) > limit:
        raise Fatal(f"{what} is larger than {limit // (1024 * 1024)} MB")
    mime = response.headers.get("content-type", "").split(";")[0].strip() or None
    return response.content, mime


async def _image(client: httpx.AsyncClient, spec: JobSpec) -> str | None:
    if spec.image:
        return spec.image if spec.image.startswith("data:") else f"data:image/jpeg;base64,{spec.image}"
    if not spec.image_url:
        return None
    content, mime = await _download(client, spec.image_url, MAX_IMAGE_BYTES, "image")
    return f"data:{mime or 'image/jpeg'};base64,{base64.b64encode(content).decode()}"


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


def _chat_text(payload: dict[str, Any]) -> str:
    try:
        content = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return ""
    if content is None:
        return ""
    return content if isinstance(content, str) else json.dumps(content)


def _embedding_summary(payload: dict[str, Any]) -> str:
    try:
        vectors = payload["data"]
        return f"{len(vectors)} embeddings, {len(vectors[0]['embedding'])} dimensions"
    except (KeyError, IndexError, TypeError):
        return ""


async def _audio(client: httpx.AsyncClient, spec: JobSpec) -> tuple[str, bytes]:
    if spec.audio_url:
        content, _ = await _download(client, spec.audio_url, MAX_AUDIO_BYTES, "audio")
        return posixpath.basename(urlsplit(spec.audio_url).path) or "audio", content
    try:
        return "audio", base64.b64decode(spec.audio or "", validate=True)
    except (binascii.Error, ValueError) as exc:
        raise Fatal("audio is not valid base64") from exc


async def _post(client: httpx.AsyncClient, node: Node, path: str, **kwargs: Any) -> httpx.Response:
    headers = {"Authorization": f"Bearer {node.api_key}"} if node.api_key else {}
    try:
        response = await client.post(
            f"{node.endpoint}{path}",
            headers=headers,
            timeout=httpx.Timeout(node.timeout, connect=10),
            **kwargs,
        )
    except httpx.HTTPError as exc:
        raise Retryable(f"request failed: {exc!r}") from exc
    _check(response, "endpoint")
    return response


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError as exc:
        raise Retryable("endpoint returned invalid JSON") from exc
    if not isinstance(payload, dict):
        raise Retryable("endpoint returned unexpected JSON")
    return payload


async def execute(client: httpx.AsyncClient, node: Node, model: str, spec: JobSpec) -> tuple[str, dict[str, Any]]:
    if spec.kind == "embeddings":
        body = {**(spec.request or {}), "model": model}
        if spec.input is not None:
            body["input"] = spec.input
        payload = _json(await _post(client, node, "/embeddings", json=body))
        return _embedding_summary(payload), payload
    if spec.kind == "transcription":
        name, content = await _audio(client, spec)
        form = {key: str(value) for key, value in (spec.request or {}).items()}
        form["model"] = model
        response = await _post(client, node, "/audio/transcriptions", data=form, files={"file": (name, content)})
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            payload = {"text": response.text}
        return str(payload.get("text", "")), payload
    payload = _json(await _post(client, node, "/chat/completions", json=await build_body(client, spec, model)))
    return _chat_text(payload), payload
