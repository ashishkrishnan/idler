<div align="center">

  <img src="idler.svg" alt="Idler logo" width="200" />

  <h1>Idler</h1>

  <p>
    <strong>A job queue for the GPU machine you already own.</strong>
  </p>

  <img src="docs/how-it-works.gif" alt="Queued jobs wait while the GPU machine is asleep; Idler wakes it, runs them, and lets it sleep again" width="720" />

  <p>
    <a href="#is-this-for-you">Is this for you?</a> •
    <a href="#get-started">Get started</a> •
    <a href="#what-you-can-do-with-it">Examples</a> •
    <a href="#more-than-one-machine">Several machines</a> •
    <a href="#commands">Commands</a> •
    <a href="#dashboard">Dashboard</a> •
    <a href="#when-something-doesnt-work">Troubleshooting</a> •
    <a href="#reference">Reference</a>
  </p>

[![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)

</div>

<br />

Your gaming PC has the only good GPU in the house. You'd like it to summarise last night's mail, describe what the camera saw, or transcribe a recording. You don't want it doing that while you're playing, and you don't want it switched on all day waiting.

Idler holds the work until the machine is free:

1. You submit a job (a prompt, an image, an audio file) from a script, a cron entry or the command line.
2. If the PC is asleep, Idler wakes it.
3. If someone is using the PC, Idler waits. If they sit down mid-job, the job is stopped and requeued.
4. The job runs against the model server already on that machine.
5. When the queue is empty, Idler puts the PC back to sleep.

```console
$ idler submit "Summarise the attached changelog in three bullets" --wait 120
- Adds offline mode for the mobile app
- Fixes a crash when importing large CSV files
- Drops support for Python 3.9

$ idler nodes
NODE       STATUS  JOBS  AGENT  MODELS
gaming-pc  online  0/1   idle   llama3.2, llava, qwen2.5-coder
pi         online  0/1   -      gemma3:1b
```

The hub is one Python process with a SQLite file. It talks to anything with an OpenAI-compatible API: Ollama, llama.cpp, LM Studio, vLLM, LiteLLM, or a cloud provider as a fallback.

## Is this for you?

**Yes, if** you have work that can wait a minute or an hour: scheduled summaries, bulk tagging or describing of photos and documents, transcription, embeddings for a search index, home automations that ask a model a question.

**No, if** you want interactive chat. Idler does not stream responses and is not a drop-in proxy for a chat UI. A wake-on-request proxy in front of your model server is the simpler tool for that. If you need load balancing across many always-on servers, a gateway such as LiteLLM does that.

## Get started

You need Python 3.11 or later and a model server that is running.

### 1. Run your first job (about five minutes)

```bash
git clone https://github.com/ashishkrishnan/idler && cd idler
pip install .

idler init --endpoint http://192.168.1.200:11434/v1   # your model server; writes idler.yaml
idler hub                                             # leave running

# in another terminal
idler submit "Say hello in five words" --wait 60
```

`idler init` asks the server which models it has and picks one for the default route. `idler check` re-reads the config at any time and tells you which nodes answer and whether each route's model exists.

### 2. Let it wake and sleep the machine

Add `wake` and `shutdown` to the node in `idler.yaml`, then restart the hub:

```yaml
nodes:
  local:
    endpoint: http://192.168.1.200:11434/v1
    wake:
      mac: "AA:BB:CC:DD:EE:FF"
      broadcast: 192.168.1.255
    shutdown:
      via: agent
      after_idle: 10m
```

Test each half before trusting it: `idler sleep local`, wait, then `idler wake local` and watch `idler nodes`. Wake-on-LAN needs BIOS and network-card settings that Idler cannot change for you; [docs/wake-and-sleep.md](docs/wake-and-sleep.md) lists them, and covers hardware controllers that press the power button or pick the OS on a dual-boot machine.

Idler only puts a machine to sleep if Idler woke it. A PC you turned on yourself is left alone.

### 3. Keep it out of your way

Install the agent on the PC so the hub knows when someone is there:

```bash
idler agent --hub http://192.168.1.10:8000 --node local \
  --busy-process steam.exe --sleep-command "systemctl poweroff"
```

It reports keyboard and mouse activity, full-screen apps, named processes and GPU load. It is also what carries out `shutdown: via: agent`. [docs/agent.md](docs/agent.md) has the install steps for Linux and Windows so it starts on its own.

### 4. Run the hub as a service

- **systemd:** copy `deploy/idler-hub.service` to `/etc/systemd/system/`, put your config at `/etc/idler/idler.yaml`, then `systemctl enable --now idler-hub`.
- **Docker:** put `idler.yaml` in `./data` and run `docker compose up -d`. It uses host networking so Wake-on-LAN broadcasts reach your LAN, which works on Linux hosts only.

Set `hub.api_key` before exposing the hub beyond your own machine, and export `IDLER_API_KEY` wherever you run `idler` commands.

## What you can do with it

**Ask about an image** (a file, or a URL the hub fetches when the job runs):

```bash
idler submit "Is there a person at the door?" --image http://192.168.1.60/snapshot.jpg -r vision
```

**Transcribe a recording** on a node that serves a Whisper-style endpoint:

```bash
idler submit --transcribe ~/recordings/standup.m4a -m whisper-large-v3 --wait 300
```

**Embed text** for a search index:

```bash
idler submit --embed "the quick brown fox" -m nomic-embed-text --json
```

**Pipe something in:**

```bash
git log --since=yesterday --oneline | idler submit - --system "Write a short standup update from these commits"
```

**Run it every night.** Define the job once and schedule it in `idler.yaml`; the PC is woken, used and put back to sleep without you:

```yaml
templates:
  camera-check:
    route: vision
    prompt: Describe anything unusual in this image.
    image_url: http://192.168.1.60/snapshot.jpg
    callback_url: http://homeassistant.local:8123/api/webhook/camera-check

schedules:
  - cron: "0 * * * *"
    template: camera-check
```

**Prefer the PC, fall back to the cloud** if the job has waited too long:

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

**Call it from code.** Everything the CLI does is an HTTP request:

```python
import httpx

job = httpx.post(
    "http://192.168.1.10:8000/jobs",
    params={"wait": 120},
    json={"route": "code", "prompt": "Explain this stack trace: ..."},
    timeout=150,
).json()
print(job["state"], job["result"])
```

## More than one machine

One hub can manage any number of machines, and any number of services can send it jobs. Services name a route; the hub picks the machine.

```yaml
nodes:
  gpu-node-1:
    endpoint: http://gpu-node-1:11434/v1
    wake: { mac: "aa:bb:cc:dd:ee:01" }
    shutdown: { via: agent }
  dgx-spark-2:
    endpoint: http://dgx-spark-2:8000/v1
    concurrency: 4
    wake: { mac: "aa:bb:cc:dd:ee:02" }
    shutdown: { via: agent }

routes:
  default:
    model: llama3.2
    nodes: [gpu-node-1, dgx-spark-2]
    wake_more_after: 5m
```

- A job runs on the first machine in the route that is awake, not in use and has a free slot, so work spills over to `dgx-spark-2` whenever it is already on.
- If every machine is asleep, only the first is woken.
- With `wake_more_after`, a backlog wakes the next machine: once a job has waited 5 minutes behind a busy `gpu-node-1`, `dgx-spark-2` is woken too. A third machine would follow at 10 minutes. Without it, a busy machine is never a reason to wake another.
- `concurrency` is how many jobs a machine runs at once.

Each service can name itself so you can tell its jobs apart on the dashboard and in `idler jobs --client mailer`:

```bash
curl -X POST http://hub:8000/jobs -H 'Content-Type: application/json' \
  -d '{"route": "default", "client": "mailer", "prompt": "Summarise the mail from last night"}'
```

From the command line, pass `--client mailer` or set `IDLER_CLIENT`. Jobs from all services share one queue, ordered by `priority` and then age.

## Commands

| Command | |
| --- | --- |
| `idler init` | Write a starter config for one model server |
| `idler check` | Validate the config, probe the nodes, check route models |
| `idler hub` | Run the hub |
| `idler agent` | Report whether this machine is in use |
| `idler submit` | Submit a job; `--wait N` returns the result |
| `idler jobs`, `idler job <id>`, `idler cancel <id>` | List, show, cancel |
| `idler nodes` | Node status |
| `idler wake <node>`, `idler sleep <node>` | Manual power control |

Client commands read `IDLER_HUB` (default `http://localhost:8000`) and `IDLER_API_KEY`; `idler submit` also reads `IDLER_CLIENT`. Add `--json` for the raw response.

## Dashboard

Open `http://<hub>:8000/dashboard/`. If `hub.api_key` is set, the page asks for it once. A switch in the header picks between two views:

- **Live** draws each machine with its queue: jobs wait on the left, the line shows a wake or a run in progress, and the screen shows what the machine is doing.
- **List** has the counts for today and tables of running, queued and finished jobs, with the reason each queued job is waiting.

In both, click a job to read its prompt and result or to cancel it.

<img src="docs/screenshots/dashboard-live.png" alt="Live view: one machine working through its queue, another being woken for two waiting jobs" width="820" />

<img src="docs/screenshots/dashboard.png" alt="List view with one job running, one waiting for a machine to wake, and three done today" width="820" />

## When something doesn't work

| What you see | Likely cause |
| --- | --- |
| Job stays `queued`, node `offline` | No `wake` settings on the node, or the wake isn't reaching it. Try `idler wake <node>`. |
| Node goes `waking` then `unreachable` | The machine didn't answer in time. Check BIOS and NIC Wake-on-LAN settings, the broadcast address, and that the model server starts at boot without a login. Idler retries after the cooldown. |
| Node shows `in_use` | The agent reports a person at the machine. `idler nodes` shows why; `idler agent --once` on that machine shows the live signals. |
| Node shows `no_endpoint` | The machine is on but the model server isn't answering, for example it is booted into another OS. |
| Job `failed` with a 404 | The node doesn't have that model. `idler check` lists what each node serves. |
| The PC never goes back to sleep | Idler didn't wake it (it only sleeps machines it woke), the agent isn't running with `--sleep-command`, or jobs are still queued for it. |
| `error: the hub rejected the API key` | Set `IDLER_API_KEY` to match `hub.api_key`. |

The hub logs every wake, sleep, start and finish, which is the first place to look.

## Reference

- [Configuration](docs/configuration.md): nodes, routes, templates, schedules, hub settings
- [Jobs and API](docs/jobs-and-api.md): job fields, states, HTTP endpoints
- [The agent](docs/agent.md): signals and install steps per OS
- [Wake and sleep](docs/wake-and-sleep.md): Wake-on-LAN setup and hardware controllers
- [idler.example.yaml](idler.example.yaml): a fuller example config

## Security

Set `hub.api_key` and keep the hub on your LAN or a VPN. Anyone who can reach it can spend your GPU time and cloud credit, and `image_url` and `audio_url` make the hub fetch URLs on a caller's behalf.

## Status

The scheduling logic is covered by tests, and the hub and CLI have been run end to end against a stand-in model server (wake hook, job, sleep hook, restart with jobs queued, agent on macOS). Not yet tested on real hardware: Wake-on-LAN delivery, the Windows and Linux presence signals, the Windows installer script, the systemd units, the Docker image, and transcription against a real Whisper server.

## Development

```bash
python -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
```

## License

Apache 2.0
