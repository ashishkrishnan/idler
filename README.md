# AXON: The Task Queue for Home Labs

AXON is a distributed job queue designed for your home infrastructure. It allows you to run code, analyze images, and render video by routing tasks to the most appropriate machine on your network.

Think of it as a **load balancer for your hardware**:
*   **Heavy jobs** (Video/AI) go to your powerful Gaming PC.
*   **Light jobs** (Sensors/Voice) go to your Raspberry Pi.
*   **Gaming Mode:** If you start playing a game, AXON stops sending jobs to your PC.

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
  - AXON_OLLAMA_URL=http://10.0.0.50:11434 # Point to DGX IP
```

**Benefit:** AXON manages the queue. If you send 50 jobs, AXON holds them in Redpanda and feeds them to the DGX one by one (or as configured), preventing OOM crashes on the expensive hardware.

## 📡 API Usage & Templates

AXON supports **Job Templates** to simplify complex requests.

**1. Create a Template (`axon-core/templates.json`):**
```json
"nightly_render": {
  "job_type": "JOB_VIDEO",
  "payload": { "bucket_path": "dailies/latest.mp4", "preset": "1080p" }
}
```

**2. Schedule it (Cron):**
```bash
# Run every night at 2 AM
curl -X POST "http://localhost:8000/schedule?template_id=nightly_render&cron=0%202%20*%20*%20*"
```

**3. Override it (Ad-hoc):**
```bash
# Run now, but change the preset
curl -X POST "http://localhost:8000/submit?template_id=nightly_render" \
     -d '{ "preset": "4k_hevc" }'
```

## 📄 License
Apache 2.0
