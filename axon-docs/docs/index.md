# Welcome to AXON

**A**gentic **X**-platform **O**rchestration **N**etwork.

AXON is an open-source, privacy-first AI orchestration platform designed for hybrid home labs. It serves as the "nervous system" connecting your disparate hardware—from Raspberry Pis to RTX 4090s and Cloud APIs—into a single, intelligent organism.

## Key Features

* **State-Aware Routing:** Respects "Gaming Mode" (Windows) vs "Worker Mode" (Linux).
* **Local-First:** Prioritizes local silicon; offloads to cloud only via strict policy.
* **Universal Agent:** A single software client runs on every node to report status and capability.
* **Implicit Fallback:** Jobs are never lost; they cascade from Preferred $\to$ Fallback $\to$ Queue.

## Components

| Component | Role | Technology |
| :--- | :--- | :--- |
| **axon-core** | The Spine. Central Orchestrator. | FastAPI, Redpanda |
| **axon-agent** | The Universal Client. | Python |
| **axon-trigger** | The Hardware Hand. | Python, WoL |
