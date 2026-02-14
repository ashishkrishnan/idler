import platform
import os
import sys
import uuid

# Add the current directory to sys.path to ensure local imports work
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from modes import ReporterMode, WorkerMode, EdgeMode

def get_agent_id():
    # Generate a persistent ID or use MAC address in production
    return f"agent-{uuid.getnode()}"

def main():
    os_type = platform.system()
    hostname = platform.node()
    agent_id = get_agent_id()
    
    print(f"AXON Agent starting on {hostname} ({os_type})...")

    # Determine mode based on OS or Environment Variable override
    # Default heuristics:
    # Windows -> Reporter (Likely a gaming PC)
    # Linux (x86_64) -> Worker (Likely a server)
    # Linux (aarch64) -> Edge (Likely a Pi)
    
    mode = os.getenv("AXON_MODE")

    if not mode:
        if os_type == "Windows":
            mode = "reporter"
        elif os_type == "Linux":
            # Simple arch check
            if "aarch64" in platform.machine():
                mode = "edge"
            else:
                mode = "worker"
        else:
            mode = "worker" # Default fallback

    print(f"Selected Mode: {mode.upper()}")

    if mode == "reporter":
        agent = ReporterMode(agent_id)
    elif mode == "worker":
        agent = WorkerMode(agent_id)
    elif mode == "edge":
        agent = EdgeMode(agent_id)
    else:
        print(f"Unknown mode: {mode}")
        return

    try:
        agent.run_loop()
    except KeyboardInterrupt:
        print("Agent shutting down...")

if __name__ == "__main__":
    main()
