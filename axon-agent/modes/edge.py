import time
import psutil
import socket
import requests
import asyncio
import json
import os
from aiokafka import AIOKafkaProducer

class EdgeMode:
    def __init__(self, agent_id, core_url):
        self.agent_id = agent_id
        self.core_url = core_url
        self.hostname = socket.gethostname()
        self.voice_listening = True
        self.broker_url = os.getenv("AXON_REDPANDA_BROKERS", "localhost:9092")
        self.producer = None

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
        
        # Init Producer
        self.producer = AIOKafkaProducer(bootstrap_servers=self.broker_url)
        try:
            await self.producer.start()
        except:
            print(f"[{self.agent_id}] Failed to connect to Kafka")
            self.producer = None
        
        while True:
            stats = self.get_stats()
            print(f"[{self.agent_id}] Edge Status: {stats}")
            
            payload = {
                "id": self.agent_id,
                "os": "linux-arm",
                "hostname": self.hostname,
                "status": "STATE_LISTENING",
                "mode": "edge",
                "stats": stats
            }
            
            try:
                if self.producer:
                    await self.producer.send_and_wait("system-heartbeats", json.dumps(payload).encode('utf-8'))
                else:
                    requests.post(f"{self.core_url}/heartbeat", json=payload, timeout=2)
            except Exception as e:
                pass # Silent fail on edge is fine to avoid spam
                
            await asyncio.sleep(10) # Less frequent updates
