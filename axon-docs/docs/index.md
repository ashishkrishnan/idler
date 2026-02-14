# Welcome to AXON

**A**gentic **X**-platform **O**rchestration **N**etwork.

AXON is an open-source, privacy-first AI orchestration platform designed for hybrid home labs. It serves as the "nervous system" connecting your disparate hardware—from Raspberry Pis to RTX 4090s and Cloud APIs—into a single, intelligent organism.

## Key Features

* **State-Aware Routing:** Respects "Gaming Mode" (Windows) vs "Worker Mode" (Linux).
* **Local-First:** Prioritizes local silicon; offloads to cloud only via strict policy.
* **Universal Agent:** A single software client runs on every node to report status and capability.
* **Implicit Fallback:** Jobs are never lost; they cascade from Preferred $\to$ Fallback $\to$ Queue.
* **Multi-Modal Support:** Handles Text, Code, Vision, and Video rendering tasks.
* **Cloud Integration:** Seamlessly offloads to OpenAI/Gemini when local resources are busy.

## Components

| Component | Role | Technology |
| :--- | :--- | :--- |
| **axon-core** | The Spine. Central Orchestrator. | FastAPI, Redpanda |
| **axon-agent** | The Universal Client. | Python |
| **axon-trigger** | The Hardware Hand. | Python, WoL |

## Configuration

### Environment Variables
* `OPENAI_API_KEY`: For cloud fallback.
* `GEMINI_API_KEY`: For cloud fallback.
* `AXON_REDPANDA_BROKERS`: Message broker address (default: `localhost:9092`).

### settings.json
Configure policies and routing rules in `axon-core/settings.json`:

```json
{
  "slack_webhook": "https://hooks.slack.com/services/...",
  "routing_rules": {
    "code": { "preferred": "COMPUTE_HEAVY", "fallback": ["COMPUTE_CLOUD"] }
  }
}
```
