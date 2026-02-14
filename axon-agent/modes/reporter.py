import psutil
import time
import requests
import socket
import asyncio

class ReporterMode:
    def __init__(self, agent_id, core_url):
        self.agent_id = agent_id
        self.core_url = core_url
        self.gaming_processes = ["steam.exe", "discord.exe", "League of Legends.exe", "r5apex.exe"]
        self.hostname = socket.gethostname()

    def is_gaming(self):
        # Scan running processes for known game executables
        # Optimized: checking process names is fast, but iterating all can be slow.
        # caching or simpler checks might be needed for very slow machines, but fine for PC.
        try:
            for proc in psutil.process_iter(['name']):
                if proc.info['name'] in self.gaming_processes:
                    return True
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            pass
        return False

    def send_heartbeat(self, status):
        payload = {
            "id": self.agent_id,
            "os": "windows",
            "hostname": self.hostname,
            "status": status,
            "mode": "reporter"
        }
        try:
            # In a real deployment, this URL would be parameterized
            requests.post(f"{self.core_url}/heartbeat", json=payload, timeout=2)
        except requests.RequestException as e:
            print(f"[{self.agent_id}] Failed to send heartbeat: {e}")

    async def run_loop(self):
        print(f"[{self.agent_id}] Starting Reporter Mode (Windows)...")
        print(f"[{self.agent_id}] Target Core: {self.core_url}")
        
        while True:
            is_gaming = self.is_gaming()
            status = "STATE_BATTLESTATION" if is_gaming else "STATE_IDLE"
            
            print(f"[{self.agent_id}] Status: {status}")
            # Making the network call blocking is okay for now as it's low frequency
            # In a highly scalable system, we'd use aiohttp
            self.send_heartbeat(status)
            
            await asyncio.sleep(5)
