import psutil
import time

class ReporterMode:
    def __init__(self, agent_id):
        self.agent_id = agent_id
        self.gaming_processes = ["steam.exe", "discord.exe", "League of Legends.exe"]

    def is_gaming(self):
        # Scan running processes for known game executables
        for proc in psutil.process_iter(['name']):
            if proc.info['name'] in self.gaming_processes:
                return True
        return False

    def run_loop(self):
        print(f"[{self.agent_id}] Starting Reporter Mode (Windows)...")
        while True:
            status = "STATE_BATTLESTATION" if self.is_gaming() else "STATE_IDLE"
            # In a real implementation, this would POST to the Core
            print(f"[{self.agent_id}] Heartbeat: {status}")
            time.sleep(5)
