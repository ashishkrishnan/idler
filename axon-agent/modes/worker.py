import asyncio
import json
import logging
import socket
import requests
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer

class WorkerMode:
    def __init__(self, agent_id, broker_url, core_url=None):
        self.agent_id = agent_id
        self.broker_url = broker_url
        self.core_url = core_url or "http://axon-core:8000" # Default internal docker DNS
        self.topic = "jobs-heavy"
        self.hostname = socket.gethostname()
        self.producer = None

    async def send_heartbeat(self):
        """Periodically send heartbeat to Core via HTTP"""
        while True:
            try:
                payload = {
                    "id": self.agent_id,
                    "os": "linux",
                    "hostname": self.hostname,
                    "status": "IDLE", # TODO: Update based on actual load
                    "mode": "worker"
                }
                # Use a short timeout to not block the event loop significantly
                # In production, use aiohttp
                requests.post(f"{self.core_url}/heartbeat", json=payload, timeout=2)
            except Exception as e:
                print(f"[{self.agent_id}] Heartbeat failed: {e}")
            
            await asyncio.sleep(5)

    async def execute_job(self, job_data):
        """Simulate job execution and report result"""
        job_id = job_data.get("id", "unknown")
        job_type = job_data.get("type", "generic")
        
        print(f"[{self.agent_id}] 🔨 Executing Job {job_id} ({job_type})...")
        
        result = None
        # Simulate work based on job type
        if job_type == "JOB_VIDEO":
            await asyncio.sleep(5) # Simulate render time
            result = "video_rendered.mp4"
        elif job_type == "JOB_CODE":
            await asyncio.sleep(2)
            result = "print('Hello World')"
        elif job_type == "JOB_VISION":
            print(f"[{self.agent_id}] 👁️ Analyzing Image...")
            await asyncio.sleep(3)
            result = "A cat sitting on a keyboard"
            print(f"[{self.agent_id}] 👁️ Image Analysis Complete: '{result}'")
        else:
            await asyncio.sleep(1)
            result = "Done"
            
        print(f"[{self.agent_id}] ✅ Job {job_id} Complete!")
        
        # Post result to results topic
        if self.producer:
            try:
                message = {
                    "job_id": job_id,
                    "status": "completed",
                    "result": result,
                    "worker_id": self.agent_id
                }
                await self.producer.send_and_wait("jobs-results", json.dumps(message).encode('utf-8'))
                print(f"[{self.agent_id}] 📤 Result sent to jobs-results")
            except Exception as e:
                print(f"[{self.agent_id}] Failed to send result: {e}")

    async def run_loop(self):
        print(f"[{self.agent_id}] Starting Worker Mode (Linux/Heavy)...")
        print(f"[{self.agent_id}] Connecting to Redpanda at {self.broker_url}...")

        # Start Heartbeat Loop
        asyncio.create_task(self.send_heartbeat())

        # Initialize Consumer and Producer
        consumer = AIOKafkaConsumer(
            self.topic,
            bootstrap_servers=self.broker_url,
            group_id=f"axon-worker-group",
            auto_offset_reset='latest'
        )
        
        self.producer = AIOKafkaProducer(bootstrap_servers=self.broker_url)

        try:
            await consumer.start()
            await self.producer.start()
            print(f"[{self.agent_id}] subscribed to {self.topic}")
            
            async for msg in consumer:
                try:
                    payload = json.loads(msg.value.decode('utf-8'))
                    print(f"[{self.agent_id}] Received job: {payload}")
                    await self.execute_job(payload)
                except json.JSONDecodeError:
                    print(f"[{self.agent_id}] Error: Invalid JSON received")
                except Exception as e:
                    print(f"[{self.agent_id}] Error processing job: {e}")
                    
        except Exception as e:
             print(f"[{self.agent_id}] Critical Error: {e}")
        finally:
            await consumer.stop()
            if self.producer:
                await self.producer.stop()
