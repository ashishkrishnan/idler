import psutil
import time
import requests
import socket
import asyncio
import json
import os
from aiokafka import AIOKafkaProducer

class ReporterMode:
    def __init__(self, agent_id, core_url):
        self.agent_id = agent_id
        self.core_url = core_url
        self.gaming_processes = ["steam.exe", "discord.exe", "League of Legends.exe", "r5apex.exe"]
        self.hostname = socket.gethostname()
        self.broker_url = os.getenv("AXON_REDPANDA_BROKERS", "localhost:9092")
        self.producer = None

    def is_gaming(self):
        # Allow forcing state for integration tests
        if os.getenv("AXON_TEST_GAMING_STATE") == "true":
            return True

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

    async def send_heartbeat(self, status):
        payload = {
            "id": self.agent_id,
            "os": "windows",
            "hostname": self.hostname,
            "status": status,
            "mode": "reporter"
        }
        try:
            if self.producer:
                await self.producer.send_and_wait("system-heartbeats", json.dumps(payload).encode('utf-8'))
            else:
                # Fallback to HTTP if Kafka unavailable
                requests.post(f"{self.core_url}/heartbeat", json=payload, timeout=2)
        except Exception as e:
            print(f"[{self.agent_id}] Failed to send heartbeat: {e}")

    async def run_loop(self):
        print(f"[{self.agent_id}] Starting Reporter Mode (Windows)...")
        print(f"[{self.agent_id}] Target Core: {self.core_url}")
        
        # Init Producer
        self.producer = AIOKafkaProducer(bootstrap_servers=self.broker_url)
        try:
            await self.producer.start()
        except:
            print(f"[{self.agent_id}] Failed to connect to Kafka, falling back to HTTP")
            self.producer = None

        while True:
            is_gaming = self.is_gaming()
            status = "STATE_BATTLESTATION" if is_gaming else "STATE_IDLE"
            
            print(f"[{self.agent_id}] Status: {status}")
            
            await self.send_heartbeat(status)
            
            await asyncio.sleep(5)
