import time
import psutil
import socket
import requests
import asyncio

class EdgeMode:
    def __init__(self, agent_id, core_url):
        self.agent_id = agent_id
        self.core_url = core_url
        self.hostname = socket.gethostname()
        self.voice_listening = True

    def get_stats(self):
        # Basic stats for health check
        return {
            "cpu_percent": psutil.cpu_percent(interval=1),
            "memory_percent": psutil.virtual_memory().percent,
            "temp": self.get_temp() 
        }

    def get_temp(self):
        # Specific for Pi or Linux generally
        try:
            temps = psutil.sensors_temperatures()
            if 'cpu_thermal' in temps:
                return temps['cpu_thermal'][0].current
            elif 'coretemp' in temps:
                return temps['coretemp'][0].current
            return None
        except:
            return None

    def listen_for_wake_word(self):
        # Mocking Voice Activation (Snowboy/Porcupine placeholder)
        # In reality, this would be a separate thread or process
        pass

    async def run_loop(self):
        print(f"[{self.agent_id}] Starting Edge Mode (Pi/Light)...")
        
        while True:
            stats = self.get_stats()
            print(f"[{self.agent_id}] Edge Status: {stats}")
            
            try:
                requests.post(f"{self.core_url}/heartbeat", json={
                    "id": self.agent_id,
                    "os": "linux-arm",
                    "hostname": self.hostname,
                    "status": "STATE_LISTENING",
                    "stats": stats
                }, timeout=2)
            except requests.RequestException:
                pass # Silent fail on edge is fine to avoid spam
                
            await asyncio.sleep(10) # Less frequent updates
