import time

class WorkerMode:
    def __init__(self, agent_id):
        self.agent_id = agent_id

    def run_loop(self):
        print(f"[{self.agent_id}] Starting Worker Mode (Linux/Heavy)...")
        # Placeholder for Redpanda consumer loop
        while True:
            # Check for jobs
            # If job received, execute task
            print(f"[{self.agent_id}] Worker polling for jobs...")
            time.sleep(5)
