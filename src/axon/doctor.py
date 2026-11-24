from __future__ import annotations

from typing import Callable

import httpx

from .config import Config


def _models(http: httpx.Client, endpoint: str, api_key: str | None) -> list[str] | None:
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        response = http.get(f"{endpoint}/models", headers=headers, timeout=4)
        if response.status_code != 200:
            return None
        return [item["id"] for item in response.json().get("data", [])]
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _has(model: str, known: list[str]) -> bool:
    return model in known or f"{model}:latest" in known


def probe(cfg: Config, http: httpx.Client, out: Callable[[str], None] = print) -> int:
    problems = 0
    found: dict[str, list[str] | None] = {}
    for name, node in cfg.nodes.items():
        models = _models(http, node.endpoint, node.api_key)
        found[name] = models
        if models is None:
            hint = "asleep or off; it can be woken" if node.wake else "no wake settings, so jobs will wait"
            out(f"  {name}: not answering at {node.endpoint} ({hint})")
            if node.always_on or not node.wake:
                problems += 1
        else:
            listed = ", ".join(models[:6]) + (" ..." if len(models) > 6 else "")
            out(f"  {name}: online, {len(models)} models" + (f" ({listed})" if models else ""))
    for name, route in cfg.routes.items():
        for candidate in route.nodes:
            model = candidate.model or route.model
            known = cfg.nodes[candidate.node].models or found[candidate.node]
            if known and not _has(model, known):
                out(f"  route {name}: node {candidate.node} does not list model {model!r}")
                problems += 1
    return problems
