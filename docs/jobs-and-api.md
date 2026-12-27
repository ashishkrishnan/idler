# Jobs and API

## Jobs

| Field | Meaning |
| --- | --- |
| `kind` | `chat` (default), `embeddings` or `transcription` |
| `route` / `node` / `model` | Where to run |
| `template` | Start from a template |
| `prompt`, `system` | Simple text request |
| `image` | Base64 image or data URI, sent with the prompt |
| `image_url` | Fetched by the hub when the job runs and sent inline (20 MB limit) |
| `messages` | Full chat messages, used as given |
| `request` | A complete request body, passed through (model is overridden). For `embeddings` and `transcription` its fields are added to the request, for example `{"language": "en"}` |
| `input` | Text or list of texts, for `embeddings` |
| `audio` | Base64 audio, for `transcription` |
| `audio_url` | Audio fetched by the hub when the job runs (200 MB limit), for `transcription` |
| `priority` | Higher runs first |
| `ttl` | Fail the job if it has not started within this time |
| `max_attempts` | Override the hub default |
| `callback_url` | POSTed the job when it finishes |
| `client` | Name of the service sending the job (64 characters at most). Shown on the dashboard and usable as a filter |

States are `queued`, `running`, `done`, `failed`, `cancelled`. Server errors, timeouts and connection failures are retried; other 4xx responses fail the job at once.

What each kind calls on the node, and what `result` holds:

| Kind | Endpoint | `result` |
| --- | --- | --- |
| `chat` | `/chat/completions` | The reply text |
| `embeddings` | `/embeddings` | A one-line summary; the vectors are in `response` from `GET /jobs/{id}` |
| `transcription` | `/audio/transcriptions` | The transcript |

## API

| Method | Path | |
| --- | --- | --- |
| `POST` | `/jobs?wait=<seconds>` | Submit; optionally hold the request until it finishes (max 300) |
| `GET` | `/jobs?state=&client=&limit=` | List |
| `GET` | `/jobs/{id}` | Detail, including the full model response |
| `DELETE` | `/jobs/{id}` | Cancel |
| `GET` | `/nodes` | Status: `online`, `in_use`, `waking`, `going_to_sleep`, `no_endpoint`, `offline`, `unreachable` |
| `POST` | `/nodes/{name}/wake`, `/nodes/{name}/sleep` | Manual control, useful for testing your setup |
| `GET` `POST` | `/schedules` | List, create (`{"cron": ..., "template": ...}` or `{"cron": ..., "job": {...}}`) |
| `DELETE` | `/schedules/{id}` | Remove an API-created schedule |
| `GET` | `/` | Job counts and node status |
| `GET` | `/summary?window=today\|24h` | What the dashboard shows: queued jobs and why each is waiting, running jobs, and jobs finished since local midnight or in the last 24 hours |
| `GET` | `/dashboard/` | The dashboard page, no auth; it asks for the API key itself |
| `GET` | `/healthz` | Liveness, no auth |

Interactive docs are at `/docs`.
