# AXON

A job queue for the GPU machines you already own. Submit a prompt now; AXON runs it when the right machine is free, wakes that machine if it is asleep, stays out of the way while someone is using it, and puts it back to sleep afterwards.

It talks to anything with an OpenAI-compatible API (Ollama, llama.cpp, LM Studio, vLLM, LiteLLM, cloud providers). The hub is one Python process with a SQLite file. There is no broker and nothing to install on a machine unless you want presence detection or agent-driven sleep.

## What it does

- **Queues jobs durably.** Jobs are stored in SQLite, survive restarts, retry on failure, and can be fetched later or delivered to a callback URL.
- **Wakes machines on demand.** Wake-on-LAN, or an HTTP hook for a smart plug or boot controller. Packets are resent until the endpoint answers.
- **Yields to people.** An optional agent reports when someone is at the machine (keyboard and mouse, full-screen apps, named processes, GPU load). AXON will not dispatch to it or wake it, and a running job is cancelled and requeued.
- **Puts machines back to sleep.** After a quiet period, and by default only if AXON was the one that woke it.
- **Falls back on a timer.** A route lists nodes in order of preference; each can become eligible only after the job has waited a set time (for example, cloud after 30 minutes).
- **Runs on a schedule.** Cron entries and reusable job templates.

It is not a chat proxy. Requests are asynchronous, and responses are not streamed. If you only need a sleeping PC to wake for interactive chat, a wake proxy in front of your model server is the simpler tool.

## Quick start

```bash
pip install .
cp axon.example.yaml axon.yaml   # edit nodes and routes
axon check -c axon.yaml
axon hub -c axon.yaml
```

Submit a job and wait up to 60 seconds for it:

```bash
curl -X POST 'http://localhost:8000/jobs?wait=60' \
  -H 'Content-Type: application/json' \
  -d '{"route": "code", "prompt": "Write a function that merges two sorted lists"}'
```

Or submit and collect later:

```bash
curl -X POST http://localhost:8000/jobs -H 'Content-Type: application/json' \
  -d '{"route": "vision", "prompt": "What is this?", "image_url": "http://192.168.1.60/snapshot.jpg"}'
curl http://localhost:8000/jobs/<id>
```

With Docker, put `axon.yaml` in `./data` and run `docker compose up -d`. Host networking is used so Wake-on-LAN broadcasts reach your LAN; that works on Linux hosts only.

## Configuration

`axon.yaml` has five sections. `${VAR}` and `${VAR:-default}` are read from the environment. Durations accept `30s`, `10m`, `2h`. Unknown keys are rejected.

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

A node is online when `GET {endpoint}/models` returns 200.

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

Nodes are tried in order. The first one that is online, free and not in use gets the job. If none is ready, the first one that can be woken is woken. A node with `after` is ignored until the job has waited that long. A route named `default` is used when a job names no route, node or model.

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
| `database` | `axon.db` | SQLite file |
| `api_key` | none | Require `Authorization: Bearer <key>` on everything except `/healthz` |
| `notify_webhook` | none | POSTs `{"text": ...}` when a job fails or a wake times out (Slack-compatible) |
| `max_attempts` | `3` | Tries per job; being preempted does not count |
| `retry_backoff` | `15s` | Multiplied by the attempt number |
| `agent_ttl` | `45s` | An agent report older than this is ignored |
| `startup_grace` | `15s` | After starting, wait this long for agents before dispatching or waking |

## Jobs

| Field | Meaning |
| --- | --- |
| `route` / `node` / `model` | Where to run |
| `template` | Start from a template |
| `prompt`, `system` | Simple text request |
| `image` | Base64 image or data URI, sent with the prompt |
| `image_url` | Fetched by the hub when the job runs and sent inline (20 MB limit) |
| `messages` | Full chat messages, used as given |
| `request` | A complete chat-completions body, passed through (model is overridden) |
| `priority` | Higher runs first |
| `ttl` | Fail the job if it has not started within this time |
| `max_attempts` | Override the hub default |
| `callback_url` | POSTed the job when it finishes |

States are `queued`, `running`, `done`, `failed`, `cancelled`. Server errors, timeouts and connection failures are retried; other 4xx responses fail the job at once.

## API

| Method | Path | |
| --- | --- | --- |
| `POST` | `/jobs?wait=<seconds>` | Submit; optionally hold the request until it finishes (max 300) |
| `GET` | `/jobs?state=&limit=` | List |
| `GET` | `/jobs/{id}` | Detail, including the full model response |
| `DELETE` | `/jobs/{id}` | Cancel |
| `GET` | `/nodes` | Status: `online`, `in_use`, `waking`, `going_to_sleep`, `no_endpoint`, `offline`, `unreachable` |
| `POST` | `/nodes/{name}/wake`, `/nodes/{name}/sleep` | Manual control, useful for testing your setup |
| `GET` `POST` | `/schedules` | List, create (`{"cron": ..., "template": ...}` or `{"cron": ..., "job": {...}}`) |
| `DELETE` | `/schedules/{id}` | Remove an API-created schedule |
| `GET` | `/` | Job counts and node status |
| `GET` | `/healthz` | Liveness, no auth |

Interactive docs are at `/docs`.

## The agent

Run it on a machine to tell the hub when a person is using it. It uses only the Python standard library and opens no ports.

```bash
axon agent --hub http://192.168.1.10:8000 --node gaming-pc \
  --busy-process steam.exe --sleep-command "systemctl suspend"
```

| Signal | Windows | Linux | macOS |
| --- | --- | --- | --- |
| Keyboard and mouse (`--idle-after`, default 5m) | last input time | a graphical session that is active, unlocked and not idle | HID idle time |
| Full-screen app, game or presentation | yes | no | no |
| Named processes (`--busy-process`) | yes | yes | yes |
| GPU load (`--gpu-busy`, default 30%) | `nvidia-smi` | `nvidia-smi` | no |

GPU load alone is ignored while AXON has a job on that node, so its own work is not mistaken for a person. `axon agent --once` prints the current signals and exits.

`--sleep-command` is what runs when the hub asks the machine to sleep (`shutdown: via: agent`). The hub can only ask; the command is whatever you set locally. Examples: `systemctl suspend` on Linux, `shutdown /h` on Windows.

On a dual-boot machine, run the agent on the side without a model server too. The hub then sees the machine as in use, not asleep, and leaves it alone.

On Windows the agent must run in the logged-in user's session (a logon task, not a service) to see input and full-screen state.

## Getting wake and sleep to work

- Enable Wake-on-LAN in the BIOS (often: disable ErP, enable resume by PCI-E) and on the network card (`ethtool -s <nic> wol g` on Linux; "Wake on Magic Packet" on Windows).
- On Windows, turn off Fast Startup, or wake from a full shutdown will not work.
- Use your subnet's broadcast address (for example `192.168.1.255`) if the default `255.255.255.255` does not reach the machine.
- The model server must start at boot without anyone logging in.
- Test each half on its own with `POST /nodes/<name>/wake` and `/sleep` before relying on it.

## Using a hardware controller

The `url` hooks fit a controller that presses the PC's power button, such as [Sparkplug](https://github.com/ashishkrishnan/sparkplug). On a dual-boot machine it also picks the OS:

```yaml
nodes:
  gaming-pc:
    endpoint: http://192.168.0.10:11434/v1
    wake:
      url: http://sparkplug/wake
      params: {os: ubuntu}
      headers: {Authorization: "Bearer ${SPARKPLUG_TOKEN}"}   # only if the controller has a token set
      status_url: http://sparkplug/status
      restart_url: http://sparkplug/restart                   # optional, see below
      timeout: 5m
    shutdown:
      via: url
      url: http://sparkplug/shutdown
      headers: {Authorization: "Bearer ${SPARKPLUG_TOKEN}"}
      after_idle: 10m
```

- **Replies.** A hook that answers `409` (already on) or `429` (busy or cooling down) is not an error. AXON keeps resending until the endpoint answers or the wake times out, so a job that arrives during the controller's cooldown starts once the cooldown ends.
- **`status_url`.** Before waking, AXON asks the controller whether the PC is powered. If it is on but the endpoint is down, AXON sends no wake, shows the node as `no_endpoint`, alerts once, and checks again every minute. It expects JSON with `target.power` set to `on` or `off`.
- **`restart_url`.** Opt-in. When the PC is on without its endpoint (for example, booted into Windows), a job is waiting, and the agent on that OS reports the machine idle, AXON asks the controller to restart it into the OS named in `params`. It never does this without a live agent report, or while the agent says the machine is in use. Unsaved work in the other OS can be lost, and after the job the PC is shut down, not returned to the other OS. `restart_timeout` (default 8m) is how long AXON waits for the endpoint.
- **Suspend.** Use the controller's shutdown, or a full power-off, not suspend. A controller that selects the OS by typing into the boot menu cannot tell suspended from off, and would type into the resumed session.
- **Agent on the other OS.** Run it there too. While it reports, AXON knows the machine is on without asking the controller, and it is what makes `restart_url` usable.
- **Wake-on-LAN** works too: set `wake.mac` to the controller's virtual MAC for the OS you want.

## Security

Set `hub.api_key` and keep the hub on your LAN or a VPN. Anyone who can reach it can spend your GPU time and cloud credit, and `image_url` makes the hub fetch URLs on a caller's behalf.

## Status

The scheduling logic is covered by tests, and the hub has been run end to end against a stand-in model server (wake hook, job, sleep hook, restart with jobs queued, agent on macOS). Not yet tested on real hardware: Wake-on-LAN delivery, the Windows and Linux presence signals, and the Docker image.

## Development

```bash
python -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
```

## License

Apache 2.0
