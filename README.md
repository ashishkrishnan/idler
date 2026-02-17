# AXON: Agentic X-platform Orchestration Network

**AXON** is a distributed AI orchestration fabric for hybrid home labs. It unifies your personal infrastructure—from low-power edge devices to high-performance workstations—into a single, intelligent organism. By treating your home lab as a cohesive nervous system, AXON intelligently routes workloads to the right silicon at the right time, prioritizing privacy and local compute.

## 🚀 Key Features

*   **State-Aware Routing:** Respects your machine's state (e.g., "Gaming Mode" vs "Worker Mode").
*   **Local-First:** Prioritizes local silicon; offloads to cloud (OpenAI/Gemini) only via strict policy or fallback.
*   **Universal Agent:** A single, modular client runs on every node to report status and capability.
*   **Implicit Fallback:** Jobs are never lost; they cascade from `Preferred` -> `Fallback` -> `Queue`.
*   **Multi-Modal:** Supports Text, Code, Vision, and Video Rendering jobs.

## 🏗️ Architecture

AXON consists of three primary components:

| Component | Description | Tech Stack |
| :--- | :--- | :--- |
| **axon-core** | The Brain. Central Orchestrator & API Gateway. | FastAPI, Redpanda (Kafka) |
| **axon-agent** | The Universal Client. Runs on all nodes (Worker, Reporter, Edge). | Python, psutil |
| **axon-trigger** | The Hardware Hand. Wraps WoL and Sparkplug. | Python, Wake-on-LAN |

### Agent Modes
*   **Worker Mode (Linux):** Heavy compute node. Consumes jobs from Redpanda.
*   **Reporter Mode (Windows):** Detects gaming state (e.g., Steam running) to prevent job routing.
*   **Edge Mode (Edge Hardware):** Lightweight agent for voice/sensors (e.g., Raspberry Pi, Jetson Nano, Orange Pi).

## 🛠️ Prerequisites

*   **Docker & Docker Compose** (Recommended for orchestration)
*   **Python 3.11+** (For local development)

## ⚡ Quick Start

1.  **Clone the Repository**
    ```bash
    git clone https://github.com/yourusername/axon.git
    cd axon
    ```

2.  **Start the Stack**
    This spins up Redpanda, the Core Orchestrator, and simulated Agents.
    ```bash
    docker-compose up -d --build
    ```

3.  **Submit a Job**
    Send a coding task to the orchestrator:
    ```bash
    curl -X POST "http://localhost:8000/submit?job_type=JOB_CODE" \
         -d '{"prompt": "Write a Python script to sort a list"}'
    ```

4.  **View Logs**
    Watch the worker pick up the job:
    ```bash
    docker logs -f axon-axon-worker-1
    ```

## 🌐 Distributed Deployment

To run AXON on multiple machines (e.g., a central server + a gaming PC + a Raspberry Pi):

### 1. The Core Server (The Spine)
Run the main stack on your primary server (e.g., Ubuntu/Docker). This hosts the API and the Router.

> **Note:** AXON requires an external **Redpanda** (Kafka) instance and optionally an **Ollama** instance. 
> Configure their IPs in `.env`.

1.  Clone and configure:
    ```bash
    cp .env.example .env
    # Edit .env to set REDPANDA_BROKERS and OLLAMA_URL
    ```
2.  Start the Core:
    ```bash
    docker-compose up -d --build
    ```

### 2. The Remote Agents (The Limbs)
On your other machines (Gaming PC, Pi), use the `compose.agent.yml` file.

1.  Copy `compose.agent.yml` and the `axon-agent/` directory to the remote machine.
2.  Edit `compose.agent.yml` or set env vars to point to your Core Server and Redpanda:
    ```yaml
    environment:
      - AXON_CORE_URL=http://192.168.1.100:8000
      - AXON_REDPANDA_BROKERS=192.168.1.100:9092
      - AXON_MODE=worker # or reporter, edge
    ```
3.  Start the Agent:
    ```bash
    docker-compose -f compose.agent.yml up -d --build
    ```

### 3. Portainer Deployment
For easier management, use the provided `portainer-stack.yml`.
1.  Go to **Stacks** > **Add stack** in Portainer.
2.  Paste the contents of `portainer-stack.yml`.
3.  Ensure your images are built and pushed to a registry (e.g., `ghcr.io/...`) or modify the stack to build from Git.
4.  Define environment variables (`REDPANDA_BROKERS`, etc.) in the stack configuration.

## 📡 API Usage

The Core exposes a REST API at `http://localhost:8000`.

### 1. Check System Status
```bash
curl http://localhost:8000/
# Output: {"status": "online", "system": "AXON Orchestrator"}
```

### 2. List Active Nodes
View all registered agents (Worker, Reporter, Edge).
```bash
curl http://localhost:8000/nodes
```

### 3. Submit a Coding Job (Text Generation)
Routes to a **Heavy** node (Worker) to run `llama3`.
```bash
curl -X POST "http://localhost:8000/submit?job_type=JOB_CODE" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Write a Python function to calculate Fibonacci numbers"}'
```

### 4. Submit a Vision Job (Image Analysis)
Routes to a **Heavy** node to run `llava`. Requires a Base64 encoded image.
```bash
# Example: Sending a base64 encoded image
curl -X POST "http://localhost:8000/submit?job_type=JOB_VISION" \
  -H "Content-Type: application/json" \
  -d '{
    "prompt": "What is in this image?",
    "image": "iVBORw0KGgoAAAANSUhEUgAAAAUAAAAFCAYAAACNbyblAAAAHElEQVQI12P4//8/w38GIAXDIBKE0DHxgljNBAAO9TXL0Y4OHwAAAABJRU5ErkJggg=="
  }'
```

### 5. Submit a Rendering Job (Simulation)
Routes to a **Heavy** node for simulated video processing.
```bash
curl -X POST "http://localhost:8000/submit?job_type=JOB_VIDEO" \
  -d '{}'
```

### 6. Schedule a Recurring Job
Automate tasks using Cron syntax.
```bash
# Example: Run a vision analysis every day at 8 AM
curl -X POST "http://localhost:8000/schedule?job_type=JOB_VISION&cron=0%208%20*%20*%20*" \
  -H "Content-Type: application/json" \
  -d '{
    "prompt": "Check security camera feed",
    "bucket_path": "security/cam01_latest.jpg"
  }'
```

### 7. Job Templates (Predefined Sets)
Define recurring or complex jobs in `axon-core/templates.json` and invoke them by ID.

**Template Definition:**
```json
"nightly_render": {
  "job_type": "JOB_VIDEO",
  "payload": { "bucket_path": "dailies/latest.mp4", "preset": "1080p" }
}
```

**Invoke via API:**
```bash
# Run immediately
curl -X POST "http://localhost:8000/submit?template_id=nightly_render"

# Schedule (Daily at 2 AM)
curl -X POST "http://localhost:8000/schedule?template_id=nightly_render&cron=0%202%20*%20*%20*"
```

**Override Template Params:**
You can override specific fields at runtime.
```bash
# Use template but change the resolution
curl -X POST "http://localhost:8000/submit?template_id=nightly_render" \
  -H "Content-Type: application/json" \
  -d '{ "preset": "4k_hevc" }'
```

## 🔌 Hardware Control (Sparkplug)

AXON can automatically wake up dormant nodes when jobs arrive. This is configured per "Compute Type" in `settings.json`.

### Infrastructure-Specific Configuration
Each node type must explicitly define its wake-on-demand behavior and relay URL.

```json
"infrastructure": {
  "COMPUTE_HEAVY": {
    "wake_on_demand": true,
    "wake_url": "http://192.168.1.50:80",
    "wake_params": { "os": "ubuntu" } 
  },
  "COMPUTE_RENDER": {
    "wake_on_demand": true,
    "wake_url": "http://render-farm-relay.local",
    "wake_params": { "os": "windows" }
  }
}
```

### Behavior
1.  **Job Submitted:** You send a `JOB_VIDEO` (Preferred: `COMPUTE_HEAVY`).
2.  **Check:** Core sees no `COMPUTE_HEAVY` nodes online.
3.  **Trigger:** Core looks up `infrastructure.COMPUTE_HEAVY`.
4.  **Wake:** Core sends `POST /wake?os=ubuntu` to the configured `wake_url`.

## 🗄️ Large Data Support (S3/MinIO)

AXON supports processing large files (images, videos) by fetching them directly from S3-compatible storage (MinIO) or HTTP URLs, avoiding API payload limits.

### Configuration
Set these variables in `.env` or `docker-compose.yml`:
```bash
AXON_S3_ENDPOINT=http://192.168.1.100:9000
AXON_S3_ACCESS_KEY=minioadmin
AXON_S3_SECRET_KEY=minioadmin
AXON_S3_BUCKET=axon-data
```

### Example: Analyze Image from MinIO
```bash
curl -X POST "http://localhost:8000/submit?job_type=JOB_VISION" \
  -H "Content-Type: application/json" \
  -d '{
    "prompt": "Describe this architectural diagram",
    "bucket_path": "blueprints/project_omega.png" 
  }'
```

### Example: Analyze Image from URL
```bash
curl -X POST "http://localhost:8000/submit?job_type=JOB_VISION" \
  -H "Content-Type: application/json" \
  -d '{
    "prompt": "What landmark is this?",
    "url": "https://upload.wikimedia.org/wikipedia/commons/e/e6/Paris_Night.jpg"
  }'
```

## ⚙️ Configuration

### Environment Variables
Set these in `docker-compose.yml` or your environment:
*   `OPENAI_API_KEY`: API Key for cloud fallback.
*   `GEMINI_API_KEY`: API Key for cloud fallback.
*   `AXON_REDPANDA_BROKERS`: Redpanda address (default: `redpanda:9092` internal).

### Policy Configuration (`axon-core/settings.json`)
Define how jobs move through your system:
```json
{
  "routing_rules": {
    "code": { "preferred": "COMPUTE_HEAVY", "fallback": ["COMPUTE_CLOUD"] },
    "video": { "preferred": "COMPUTE_HEAVY", "fallback": [] }
  }
}
```

## 🧪 Testing

### Unit Tests
Run the mocked test suite (no Docker required):
```bash
# Create venv and install dependencies
python3 -m venv .venv && source .venv/bin/activate
pip install -r test-requirements.txt

# Run tests
pytest tests/unit
```

### Integration Tests
Verify the full system loop (Docker required):
```bash
# Ensure stack is running
docker-compose up -d

# Run integration tests
pytest tests/integration/test_system.py
```

## 📂 Repository Structure

```
.
├── axon-core/          # Orchestrator Service
├── axon-agent/         # Universal Client Code
├── axon-trigger/       # Hardware Abstraction
├── axon-docs/          # Documentation (MkDocs)
├── tests/              # Unit and Integration Tests
├── docker-compose.yml  # Deployment Orchestration
└── architecture.md     # Design Specification
```

## 📄 License

This project is licensed under the **Apache 2.0 License**. See `LICENSE` for details.
