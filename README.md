# AXON: The Task Queue for Home Labs

AXON is a distributed job queue designed for your home infrastructure. It allows you to run code, analyze images, and render video by routing tasks to the most appropriate machine on your network.

Think of it as a **load balancer for your hardware**:
*   **Heavy jobs** (Video/AI) go to your powerful Gaming PC.
*   **Light jobs** (Sensors/Voice) go to your Raspberry Pi.
*   **Gaming Mode:** If you start playing a game, AXON stops sending jobs to your PC.

## 🧠 Architecture & LiteLLM Integration

AXON uses **LiteLLM** as a central, universal AI proxy. 

**Do I need LiteLLM on every node?** 
**No.** You only need **ONE** central LiteLLM instance on your network.

**How it works:**
1. **Discovery:** `axon-core` queries your central LiteLLM proxy to find all available models (e.g., `ollama/llama3`, `openai/gpt-4o`).
2. **Auto-Tagging:** Core automatically maps these models to job types (e.g., `llava` -> `JOB_VISION`).
3. **Queueing:** When a job is submitted, Core attaches the selected `model_target` and puts it in the Redpanda queue.
4. **Execution:** The lightweight `axon-agent` on a node (like a Gaming PC or Raspberry Pi) pulls the job, reads the target model, and sends a standard OpenAI API request back to the central LiteLLM proxy. 
5. **Routing:** LiteLLM handles the complex routing back to the specific local Ollama instance or out to the Cloud.

This decoupling means your agents are completely "dumb" and extremely lightweight.

### How does LiteLLM know about the Raspberry Pi vs Gaming PC?

**LiteLLM acts as the DNS for your AI models.** While Axon manages hardware states and queues, LiteLLM maintains the physical IP addresses of your models.

You must configure `litellm_config.yaml` to point specific models to specific physical IP addresses on your network. 

**Example `litellm_config.yaml`:**
```yaml
model_list:
  # Edge Node (Raspberry Pi)
  - model_name: ollama/mistral
    litellm_params:
      model: ollama/mistral
      api_base: http://192.168.1.150:11434 # PI IP
      
  # Heavy Node (Gaming PC)
  - model_name: ollama/llava
    litellm_params:
      model: ollama/llava
      api_base: http://192.168.1.200:11434 # Gaming PC IP
```

When Axon routes `JOB_VISION` to the heavy queue, the Gaming PC picks it up, asks the central LiteLLM proxy to execute `ollama/llava`, and LiteLLM routes the actual inference *back* to the Gaming PC's IP address.


## 🎯 What it does

1.  **Smart Routing:** You submit a job (`JOB_VISION`), AXON sends it to the machine best suited for it.
2.  **Hardware Control:** If your big server is sleeping, AXON wakes it up (WoL) just for the job.
3.  **Cloud Fallback:** If all your machines are busy (or gaming), AXON can route the request to OpenAI/Gemini instead.
4.  **Scheduled Tasks:** Run nightly maintenance or security checks automatically.

## 🚀 Quick Start (Docker Compose)

The easiest way to run AXON is using Docker.

1.  **Configure Environment:**
    Copy the example config and set your external service IPs (Redpanda/Ollama):
    ```bash
    cp .env.example .env
    # Edit .env with your IPs
    ```

2.  **Start the Stack:**
    ```bash
    docker-compose up -d --build
    ```

3.  **Submit a Job:**
    ```bash
    curl -X POST "http://localhost:8000/submit?job_type=JOB_CODE" \
         -d '{"prompt": "Write a Python script to sort a list"}'
    ```

## 🏗️ Deployment Options

### 1. Standard (Docker Compose)
Run everything on a single server or use `compose.agent.yml` to run Agents on different machines.

### 2. Hybrid (Kubernetes Core + Metal Agents)
For advanced users, you can run the "Brain" (Core + Redpanda) on a Kubernetes cluster, while keeping the "Limbs" (Agents) on bare metal (Gaming PCs, Pis).

**Why?**
*   **K8s** provides stability for the API and Queue.
*   **Bare Metal** allows Agents to easily check hardware state (GPU usage, running processes) without fighting container isolation.

**Deploy to K8s:**
```bash
kubectl apply -f k8s/namespace.yaml
kubectl apply -f k8s/configmap.yaml
kubectl apply -f k8s/redpanda.yaml
kubectl apply -f k8s/axon-core.yaml
```

## 🔌 Integrating High-Performance Hardware (DGX/Grace Blackwell)

If you have specialized compute hardware (like an NVIDIA DGX or Grace Blackwell system), you should treat it as a **Networked Inference Engine**.

**Do not install AXON directly on the bare metal** of these appliances if they run specialized OSs (DGX OS, Base Command). Instead:

1.  **Run Inference Native:** Ensure your LLM stack (Ollama, vLLM, Triton) is running on the DGX and exposed on the network (e.g., `10.0.0.50:11434`).
2.  **Run Proxy Agent:** Run an `axon-agent` container on a nearby server (or sidecar) configured to point to the DGX.

```yaml
# In compose.agent.yml
environment:
  - AXON_MODE=worker
  - AXON_LITELLM_URL=http://10.0.0.50:4000 # Point to central LiteLLM proxy
  - AXON_LITELLM_KEY=sk-your-token
```

**Benefit:** AXON manages the queue. If you send 50 jobs, AXON holds them in Redpanda and feeds them to the DGX one by one (or as configured), preventing OOM crashes on the expensive hardware.

## 📡 API Usage & Templates

The Core exposes a REST API at `http://localhost:8000`.

### 1. Check Status
```bash
curl http://localhost:8000/
# Output: {"status": "online", "system": "AXON Orchestrator"}
```

### 2. Submit Realtime Jobs
**Text/Code Generation (Llama3):**
```bash
curl -X POST "http://localhost:8000/submit?job_type=JOB_CODE" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Write a Python function to calculate Fibonacci numbers"}'
```

**Vision Analysis (LLaVA):**
```bash
curl -X POST "http://localhost:8000/submit?job_type=JOB_VISION" \
  -H "Content-Type: application/json" \
  -d '{
    "prompt": "What is in this image?",
    "image": "iVBORw0KGgoAAAANSUhEUgAAAAUAAAAFCAYAAACNbyblAAAAHElEQVQI12P4//8/w38GIAXDIBKE0DHxgljNBAAO9TXL0Y4OHwAAAABJRU5ErkJggg=="
  }'
```

### 3. Job Templates (Predefined Sets)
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

# Override at runtime
curl -X POST "http://localhost:8000/submit?template_id=nightly_render" \
     -d '{ "preset": "4k_hevc" }'
```

### 4. Schedule Recurring Jobs (Cron)
Automate tasks using Cron syntax.

**Ad-Hoc Schedule:**
```bash
# Run vision check every day at 8 AM
curl -X POST "http://localhost:8000/schedule?job_type=JOB_VISION&cron=0%208%20*%20*%20*" \
  -d '{ "bucket_path": "security/cam01_latest.jpg" }'
```

**Template Schedule:**
```bash
# Run nightly render template at 2 AM
curl -X POST "http://localhost:8000/schedule?template_id=nightly_render&cron=0%202%20*%20*%20*"
```

## ⚙️ Configuration

### Environment Variables (`.env`)
*   `REDPANDA_BROKERS`: IP of your Kafka broker (e.g., `192.168.1.100:9092`).
*   `AXON_LITELLM_URL`: IP of your central LiteLLM proxy (e.g., `http://192.168.1.100:4000`).
*   `AXON_LITELLM_KEY`: API token for LiteLLM.
*   `AXON_S3_ENDPOINT`: URL of MinIO (e.g., `http://192.168.1.100:9000`).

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

## 🔌 Hardware Control (Generic IP)

AXON can automatically wake up dormant nodes when jobs arrive. This is configured per "Compute Type" in `settings.json`.

```json
"infrastructure": {
  "COMPUTE_HEAVY": {
    "wake_on_demand": true,
    "wake_endpoint": "http://192.168.1.50:80/wake",
    "shutdown_endpoint": "http://192.168.1.50:80/shutdown",
    "wake_params": { "os": "ubuntu" } 
  }
}
```

The `wake_endpoint` can point to any HTTP-triggered hardware controller (Sparkplug, custom ESP32, etc.) that accepts wake commands.

## 🗄️ Large Data Support (S3/MinIO)

AXON supports processing large files by fetching them directly from S3/MinIO or URLs.

**Example: Analyze Image from URL**
```bash
curl -X POST "http://localhost:8000/submit?job_type=JOB_VISION" \
  -H "Content-Type: application/json" \
  -d '{
    "prompt": "What landmark is this?",
    "url": "https://upload.wikimedia.org/wikipedia/commons/e/e6/Paris_Night.jpg"
  }'
```

## 🧪 Testing

### Unit Tests
Run the mocked test suite (no Docker required):
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r test-requirements.txt
pytest tests/unit
```

### Integration Tests
Verify the full system loop (Docker required). This spins up an isolated test stack (with mock Redpanda/Ollama) and runs end-to-end scenarios.

```bash
# 1. Ensure Docker is running
docker ps

# 2. Run the integration suite
# This will automatically spin up the test stack defined in tests/integration/docker-compose.test.yml
pytest tests/integration/test_system.py
```

> **Note for macOS/Colima Users:**
> You may need to set the socket path if tests fail to connect to Docker:
> `export DOCKER_HOST="unix://${HOME}/.colima/default/docker.sock"`

## 📄 License
Apache 2.0
