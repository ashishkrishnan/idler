# Configuration

`idler.yaml` has five sections. `${VAR}` and `${VAR:-default}` are read from the environment. Durations accept `30s`, `10m`, `2h`. Unknown keys are rejected.

### nodes

```yaml
nodes:
  gaming-pc:
    endpoint: http://192.168.1.200:11434/v1   # OpenAI-compatible base URL
    api_key: ...                              # optional
    models: [llava, qwen2.5-coder]            # optional; discovered from /models if omitted
    concurrency: 1                            # jobs at once
    timeout: 10m                              # per request
    when_busy: requeue                        # or "finish": let a running job complete
    always_on: false                          # true for cloud: never probed, woken or slept
    wake:
      mac: "AA:BB:CC:DD:EE:FF"                # Wake-on-LAN
      broadcast: 192.168.1.255
      url: http://192.168.1.50/wake           # and/or an HTTP POST hook
      params: {os: ubuntu}                    # query parameters for the hook
      headers: {Authorization: Bearer ...}    # optional, for a hook that needs a token
      timeout: 4m                             # give up after this long
      resend: 15s
      cooldown: 10m                           # wait before trying again after a failed wake
    shutdown:
      via: agent                              # agent | url | command
      url: http://192.168.1.50/off            # for via: url; params and headers work here too
      command: [ssh, pc, systemctl, suspend]  # for via: command, run on the hub
      after_idle: 10m
      only_if_woken: true                     # never sleep a machine a person turned on
```

A node is online when `GET {endpoint}/models` returns 200. `wake` also accepts `status_url`, `restart_url` and `restart_timeout` for hardware controllers; see [Wake and sleep](wake-and-sleep.md).

### routes

```yaml
routes:
  code:
    model: qwen2.5-coder
    nodes:
      - gaming-pc
      - node: cloud
        model: gpt-4o-mini
        after: 30m
```

Nodes are tried in order. The first one that is online, free and not in use gets the job. If none is ready, the first one that can be woken is woken. A node with `after` is ignored until the job has waited that long.

A busy node is not by itself a reason to wake the next one. Set `wake_more_after` on the route to change that: with `wake_more_after: 5m`, the second node is woken once a job has waited 5 minutes behind a busy first node, the third at 10 minutes, and so on. A node entry can set its own `wake_after` instead. A route named `default` is used when a job names no route, node or model.

A job can also skip routes: `{"node": "pi", "model": "gemma3:1b", ...}` targets one node, and `{"model": "llava", ...}` uses any node that lists that model.

### templates and schedules

```yaml
templates:
  camera-check:
    route: vision
    prompt: Is there a person in this image?
    image_url: http://192.168.1.60/snapshot.jpg

schedules:
  - cron: "0 * * * *"
    template: camera-check
```

Fields sent with a job override the template. Schedules can also be created through the API; those persist in the database.

### hub

| Key | Default | Meaning |
| --- | --- | --- |
| `host`, `port` | `0.0.0.0`, `8000` | Listen address |
| `database` | `idler.db` | SQLite file |
| `api_key` | none | Require `Authorization: Bearer <key>` on everything except `/healthz` |
| `notify_webhook` | none | POSTs `{"text": ...}` when a job fails or a wake times out (Slack-compatible) |
| `max_attempts` | `3` | Tries per job; being preempted does not count |
| `retry_backoff` | `15s` | Multiplied by the attempt number |
| `agent_ttl` | `45s` | An agent report older than this is ignored |
| `startup_grace` | `15s` | After starting, wait this long for agents before dispatching or waking |
