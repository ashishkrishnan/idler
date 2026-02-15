import platform
import os
import sys
import uuid
import asyncio
import json

# Add the current directory to sys.path to ensure local imports work
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from modes import ReporterMode, WorkerMode, EdgeMode

def get_agent_id():
    # Generate a persistent ID or use MAC address in production
    return f"agent-{uuid.getnode()}"

def load_topics():
    # Try Docker volume path first, then local dev path
    topic_paths = ["/app/config/topics.json", "../config/topics.json", "config/topics.json"]
    for path in topic_paths:
        if os.path.exists(path):
            try:
                with open(path, "r") as f:
                    return json.load(f).get("topics", {})
            except:
                pass
    return {}

async def main():
    os_type = platform.system()
    hostname = platform.node()
    agent_id = get_agent_id()
    
    # Configuration
    core_url = os.getenv("AXON_CORE_URL", "http://localhost:8000")
    redpanda_brokers = os.getenv("AXON_REDPANDA_BROKERS", "localhost:9092")
    
    # Load topics from file, allow env var override
    topics = load_topics()
    worker_topic = os.getenv("AXON_WORKER_TOPIC", topics.get("COMPUTE_HEAVY", "jobs-heavy"))
    results_topic = os.getenv("AXON_RESULTS_TOPIC", topics.get("RESULTS", "jobs-results"))

    print(f"AXON Agent starting on {hostname} ({os_type})...")
    print(f"Core URL: {core_url}")

    # Determine mode based on OS or Environment Variable override
    mode = os.getenv("AXON_MODE")

    if not mode:
        if os_type == "Windows":
            mode = "reporter"
        elif os_type == "Linux":
            # Simple arch check
            if "aarch64" in platform.machine() or "arm" in platform.machine():
                mode = "edge"
            else:
                mode = "worker"
        else:
            mode = "worker" # Default fallback for Mac/Other

    print(f"Selected Mode: {mode.upper()}")

    agent = None
    if mode == "reporter":
        agent = ReporterMode(agent_id, core_url)
    elif mode == "worker":
        agent = WorkerMode(agent_id, redpanda_brokers, core_url, worker_topic, results_topic)
    elif mode == "edge":
        agent = EdgeMode(agent_id, core_url)
    else:
        print(f"Unknown mode: {mode}")
        return

    try:
        await agent.run_loop()
    except KeyboardInterrupt:
        print("Agent shutting down...")
    except Exception as e:
        print(f"Agent crashed: {e}")

if __name__ == "__main__":
    asyncio.run(main())
