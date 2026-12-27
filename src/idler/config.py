from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from croniter import croniter
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

_UNITS = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}
_ENV = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")
_MAC = re.compile(r"[0-9a-f]{12}")


def parse_duration(value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError(f"invalid duration: {value!r}")
    if isinstance(value, (int, float)):
        return float(value)
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([smhd]?)\s*", str(value))
    if not match:
        raise ValueError(f"invalid duration: {value!r}")
    return float(match[1]) * _UNITS[match[2]]


Duration = Annotated[float, BeforeValidator(parse_duration)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Wake(Strict):
    mac: str | None = None
    broadcast: str = "255.255.255.255"
    port: int = 9
    url: str | None = None
    params: dict[str, str] = {}
    headers: dict[str, str] = {}
    status_url: str | None = None
    restart_url: str | None = None
    restart_timeout: Duration = 480
    timeout: Duration = 240
    resend: Duration = 15
    cooldown: Duration = 600

    @field_validator("mac")
    @classmethod
    def _mac(cls, value: str | None) -> str | None:
        if value is None:
            return None
        digits = re.sub(r"[:\-.\s]", "", value).lower()
        if not _MAC.fullmatch(digits):
            raise ValueError(f"invalid MAC address: {value!r}")
        return digits

    @model_validator(mode="after")
    def _target(self) -> Wake:
        if not self.mac and not self.url:
            raise ValueError("wake needs a mac or a url")
        if self.restart_url and not self.status_url:
            raise ValueError("restart_url needs a status_url")
        return self


class Shutdown(Strict):
    via: Literal["agent", "url", "command"]
    url: str | None = None
    params: dict[str, str] = {}
    headers: dict[str, str] = {}
    command: list[str] | None = None
    after_idle: Duration = 600
    only_if_woken: bool = True

    @model_validator(mode="after")
    def _target(self) -> Shutdown:
        if self.via == "url" and not self.url:
            raise ValueError("shutdown via url needs a url")
        if self.via == "command" and not self.command:
            raise ValueError("shutdown via command needs a command")
        return self


class Node(Strict):
    endpoint: str
    api_key: str | None = None
    models: list[str] = []
    concurrency: int = Field(1, ge=1)
    always_on: bool = False
    when_busy: Literal["requeue", "finish"] = "requeue"
    timeout: Duration = 600
    wake: Wake | None = None
    shutdown: Shutdown | None = None

    @field_validator("endpoint")
    @classmethod
    def _endpoint(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("endpoint must be an http(s) URL")
        return value.rstrip("/")


class Candidate(Strict):
    node: str
    model: str | None = None
    after: Duration = 0
    wake_after: Duration | None = None


class Route(Strict):
    model: str | None = None
    wake_more_after: Duration | None = None
    nodes: list[Candidate] = Field(min_length=1)

    @field_validator("nodes", mode="before")
    @classmethod
    def _names(cls, value: Any) -> Any:
        if isinstance(value, list):
            return [{"node": item} if isinstance(item, str) else item for item in value]
        return value


class JobSpec(Strict):
    kind: Literal["chat", "embeddings", "transcription"] = "chat"
    route: str | None = None
    node: str | None = None
    model: str | None = None
    prompt: str | None = None
    system: str | None = None
    image: str | None = None
    image_url: str | None = None
    messages: list[dict[str, Any]] | None = None
    request: dict[str, Any] | None = None
    input: str | list[str] | None = None
    audio: str | None = None
    audio_url: str | None = None
    priority: int = 0
    ttl: Duration | None = None
    max_attempts: int | None = Field(None, ge=1)
    callback_url: str | None = None
    client: str | None = Field(None, max_length=64)

    def missing_content(self) -> str | None:
        if self.kind == "embeddings":
            if not self.input and "input" not in (self.request or {}):
                return "an embeddings job needs input"
        elif self.kind == "transcription":
            if not (self.audio or self.audio_url):
                return "a transcription job needs audio or audio_url"
        elif not (self.prompt or self.messages or self.request):
            return "job needs a prompt, messages or a request body"
        return None

    def merged_over(self, base: JobSpec) -> JobSpec:
        return JobSpec(**{**base.model_dump(exclude_unset=True), **self.model_dump(exclude_unset=True)})


class Schedule(Strict):
    cron: str
    template: str | None = None
    job: JobSpec | None = None

    @field_validator("cron")
    @classmethod
    def _cron(cls, value: str) -> str:
        if not croniter.is_valid(value):
            raise ValueError(f"invalid cron expression: {value!r}")
        return value

    @model_validator(mode="after")
    def _one(self) -> Schedule:
        if (self.template is None) == (self.job is None):
            raise ValueError("schedule needs exactly one of template or job")
        return self


class Hub(Strict):
    host: str = "0.0.0.0"
    port: int = 8000
    database: str = "idler.db"
    api_key: str | None = None
    notify_webhook: str | None = None
    tick: Duration = 1
    probe_interval: Duration = 5
    agent_ttl: Duration = 45
    startup_grace: Duration = 15
    max_attempts: int = Field(3, ge=1)
    retry_backoff: Duration = 15


class Config(Strict):
    hub: Hub = Hub()
    nodes: dict[str, Node] = Field(min_length=1)
    routes: dict[str, Route] = {}
    templates: dict[str, JobSpec] = {}
    schedules: list[Schedule] = []

    @model_validator(mode="after")
    def _references(self) -> Config:
        for name, route in self.routes.items():
            for candidate in route.nodes:
                if candidate.node not in self.nodes:
                    raise ValueError(f"route {name!r} uses unknown node {candidate.node!r}")
                if not (candidate.model or route.model):
                    raise ValueError(f"route {name!r} has no model for node {candidate.node!r}")
        for name, template in self.templates.items():
            if template.route and template.route not in self.routes:
                raise ValueError(f"template {name!r} uses unknown route {template.route!r}")
            if template.node and template.node not in self.nodes:
                raise ValueError(f"template {name!r} uses unknown node {template.node!r}")
        for schedule in self.schedules:
            self.candidates(self.schedule_spec(schedule))
        return self

    def schedule_spec(self, schedule: Schedule) -> JobSpec:
        if schedule.job is not None:
            return schedule.job
        if schedule.template not in self.templates:
            raise ValueError(f"schedule uses unknown template {schedule.template!r}")
        return self.templates[schedule.template]

    def expand(self, spec: JobSpec, template: str | None = None) -> JobSpec:
        if template is not None:
            if template not in self.templates:
                raise ValueError(f"unknown template {template!r}")
            spec = spec.merged_over(self.templates[template])
        problem = spec.missing_content()
        if problem:
            raise ValueError(problem)
        self.candidates(spec)
        return spec

    def candidates(self, spec: JobSpec) -> list[Candidate]:
        route_name = spec.route
        if not route_name and not spec.node and not spec.model and "default" in self.routes:
            route_name = "default"
        if route_name:
            if spec.node:
                raise ValueError("give a route or a node, not both")
            route = self.routes.get(route_name)
            if route is None:
                raise ValueError(f"unknown route {route_name!r}")
            step = route.wake_more_after
            return [
                Candidate(
                    node=c.node,
                    model=spec.model or c.model or route.model,
                    after=c.after,
                    wake_after=c.wake_after if c.wake_after is not None or step is None else step * i,
                )
                for i, c in enumerate(route.nodes)
            ]
        if spec.node:
            if spec.node not in self.nodes:
                raise ValueError(f"unknown node {spec.node!r}")
            if not spec.model:
                raise ValueError("a job sent to a node needs a model")
            return [Candidate(node=spec.node, model=spec.model)]
        if spec.model:
            found = [
                Candidate(node=name, model=spec.model)
                for name, node in self.nodes.items()
                if spec.model in node.models
            ]
            if not found:
                raise ValueError(f"no node lists model {spec.model!r}")
            return found
        raise ValueError("job needs a route, a node or a model")


def _interpolate(value: Any) -> Any:
    if isinstance(value, str):
        def replace(match: re.Match[str]) -> str:
            found = os.environ.get(match[1], match[2])
            if found is None:
                raise ValueError(f"environment variable {match[1]} is not set")
            return found

        return _ENV.sub(replace, value)
    if isinstance(value, dict):
        return {key: _interpolate(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_interpolate(item) for item in value]
    return value


def load(path: str | Path) -> Config:
    raw = yaml.safe_load(Path(path).read_text()) or {}
    return Config.model_validate(_interpolate(raw))
