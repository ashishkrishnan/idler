import time

class EdgeMode:
    def __init__(self, agent_id):
        self.agent_id = agent_id

    def run_loop(self):
        print(f"[{self.agent_id}] Starting Edge Mode (Pi/Light)...")
        # Placeholder for Voice/Sensor loop
        while True:
            # Listen for wake word
            print(f"[{self.agent_id}] Edge listening...")
            time.sleep(10)
