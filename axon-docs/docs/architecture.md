

# ---

**Project AXON: Master Design Document**

**A**gentic **X**\-platform **O**rchestration **N**etwork

## **1\. Project Overview**

**AXON** is an open-source, privacy-first AI orchestration platform designed for hybrid home labs. It serves as the "nervous system" connecting your disparate hardware—from Raspberry Pis to RTX 4090s and Cloud APIs—into a single, intelligent organism.

**Key Features:**

* **State-Aware Routing:** Respects "Gaming Mode" (Windows) vs "Worker Mode" (Linux).  
* **Local-First:** Prioritizes local silicon; offloads to cloud only via strict policy.  
* **Universal Agent:** A single software client runs on every node to report status and capability.  
* **Implicit Fallback:** Jobs are never lost; they cascade from Preferred $\\to$ Fallback $\\to$ Queue.

## ---

**2\. Repository Structure (Open Source)**

We will structure this as a modular system.

| Repository | Role | Technology |
| :---- | :---- | :---- |
| **axon-core** | **The Spine.** The central Orchestrator, API, and Queue. | Python (FastAPI), Redpanda |
| **axon-agent** | **The Universal Client.** Runs on *every* node (Pi, PC, Server). | Python (Service) |
| **axon-trigger** | **The Hardware Hand.** Wraps Sparkplug/WoL APIs. | Python / C++ (ESP32) |
| **axon-docs** | **The Manual.** Architecture, deployment, and contribution guides. | Markdown / MkDocs |

## ---

**3\. Hardware Taxonomy**

We use **Tags** to classify hardware roles. The Core uses these tags to route jobs.

| Tag | Hardware Example | Role | Axon Agent Mode |
| :---- | :---- | :---- | :---- |
| **COMPUTE\_EDGE** | Raspberry Pi 5 | Gateway / Voice | MODE\_EDGE (Reports state, handles lightweight Audio) |
| **COMPUTE\_HYBRID** | Dual Boot PC (RTX 3080\) | General Worker | MODE\_WORKER (Linux) / MODE\_REPORTER (Windows) |
| **COMPUTE\_HEAVY** | Asus GX10 | Deep Compute | MODE\_WORKER (Always on, handles Video/Code) |
| **COMPUTE\_CLOUD** | Gemini / OpenAI | Overflow | N/A (Managed by Core) |

## ---

**4\. Job Taxonomy**

Jobs are typed to ensure they land on the right hardware.

* **JOB\_TEXT**: Chat/Summary $\\to$ Hybrid  
* **JOB\_CODE**: Engineering $\\to$ Heavy (or Cloud)  
* **JOB\_PLANNING**: Agentic Loops $\\to$ Heavy  
* **JOB\_IMAGE\_GEN**: Flux/SDXL $\\to$ Heavy  
* **JOB\_VISION**: LLaVA Analysis $\\to$ Hybrid  
* **JOB\_VIDEO**: Rendering $\\to$ Heavy  
* **JOB\_VOICE**: STT/TTS $\\to$ Edge

## ---

**5\. Component Detail: axon-core (The Spine)**

**Location:** Ubuntu Server (Docker)

**Responsibilities:**

1. **API Gateway:** Receives POST /submit tasks.  
2. **State Machine:** tracks the state of every node via heartbeats.  
3. **Router:** Decides Provider \= f(JobType, Policy, MachineState).  
4. **Audit:** Logs failures to Slack.

**Configuration (settings.json):**

JSON

{  
  "policies": {  
    "global\_cloud\_offload": false,  
    "gaming\_mode\_behavior": "queue"   
  },  
  "routing\_rules": {  
    "code": { "preferred": "COMPUTE\_HEAVY", "fallback": \["COMPUTE\_CLOUD"\] },  
    "video": { "preferred": "COMPUTE\_HEAVY", "fallback": \[\] }  
  }  
}

## ---

**6\. Component Detail: axon-agent (The Universal Client)**

A single codebase installed on all machines. It detects its config and behaves accordingly.

**Modes:**

* **MODE\_REPORTER (Windows):**  
  * **Behavior:** Checks process list (is Steam running?).  
  * **Heartbeat:** {"id": "pc-1", "os": "windows", "status": "STATE\_BATTLESTATION"}.  
  * **Action:** Does *not* consume jobs. Prevents Shutdown.  
* **MODE\_WORKER (Ubuntu/Heavy):**  
  * **Behavior:** Connects to Redpanda.  
  * **Heartbeat:** {"id": "pc-1", "os": "linux", "status": "STATE\_WORKER", "slots\_free": 2}.  
  * **Action:** Consumes jobs based on capabilities (text, code, vision).  
* **MODE\_EDGE (Pi):**  
  * **Behavior:** Light capability report.  
  * **Action:** Can accept JOB\_VOICE tasks (Whisper).

## ---

**7\. Component Detail: axon-trigger (The Hardware Wrapper)**

This is the abstraction layer for physical world interactions.

**Role:**

* IP-based interface for hardware controllers (Sparkplug, custom ESP32, etc.)
* Standardizes Wake-on-LAN (WoL) calls as fallback
* Provides a clean Python Interface for axon-core

**Configuration (settings.json):**

```json
{
  "infrastructure": {
    "COMPUTE_HEAVY": {
      "wake_on_demand": true,
      "wake_endpoint": "http://192.168.1.50:80/wake",
      "shutdown_endpoint": "http://192.168.1.50:80/shutdown",
      "wake_params": { "os": "ubuntu" }
    }
  }
}
```

**Code Example (axon-trigger/interface.py):**

Python

class AxonTrigger:  
    def \_\_init\_\_(self, wake\_endpoint: str, shutdown\_endpoint: Optional\[str\] = None, wake\_params: Optional\[dict\] = None)

    def wake(self, os\_type: str = None, strategy: str = None, force: bool = False):  
        """Trigger wake via HTTP endpoint"""

    def shutdown(self):  
        """Trigger shutdown via HTTP endpoint"""

    def wake\_on\_lan(self, mac\_address: str):  
        """Legacy WoL fallback"""

## ---

**8\. Operational Lifecycle (The "Happy Path")**

1. **Submission:** User submits a **Video Render** job (JOB\_VIDEO).  
2. **Routing (Core):**  
   * Core checks settings.json: Preferred is COMPUTE\_HEAVY.  
   * Core checks axon-agent heartbeat from Heavy Node.  
3. **State Check:**  
   * *Scenario A (Online):* Heavy Node is IDLE. Job sent.  
   * *Scenario B (Offline):* Heavy Node is OFFLINE.  
4. **Trigger (Scenario B):**  
   * Core calls axon-trigger.  
   * axon-trigger hits Sparkplug.  
   * Sparkplug wakes Heavy Node.  
   * Core queues job to Redpanda.  
5. **Processing:**  
   * Heavy Node boots, axon-agent starts in MODE\_WORKER.  
   * Agent pulls job, renders video.  
6. **Completion:**  
   * Agent posts result back to Core.  
   * Core alerts Slack.

## ---

**9\. Implementation Roadmap**

### **Phase 1: The Foundation**

* \[ \] **Repo Setup:** Initialize axon-core, axon-agent, axon-trigger.  
* \[ \] **Infrastructure:** Deploy Redpanda on Spine. Setup Networking.  
* \[ \] **Core Logic:** Implement the Router and Policy Engine in Python.

### **Phase 2: The Universal Agent**

* \[ \] **Reporter Mode:** Create the Windows script to detect Gaming state.  
* \[ \] **Worker Mode:** Create the Linux consumer to run Ollama jobs.  
* \[ \] **Edge Mode:** Optimize for Pi 5 (Voice only).

### **Phase 3: The Physical Link**

* \[ \] **Trigger Integration:** Build the axon-trigger library to talk to your existing ESP32 Sparkplug.  
* \[ \] **Lifecycle Testing:** Verify Wake-on-LAN flows and Auto-Shutdown logic.

### **Phase 4: Multi-Modal & Cloud**

* \[ \] **Cloud Plugins:** Add Gemini/OpenAI adapters to Core.  
* \[ \] **Vision Support:** Enable Base64 image passing over the LAN.  
* \[ \] **Slack Audit:** Polish the failure reporting.