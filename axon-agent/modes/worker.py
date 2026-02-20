import asyncio
import json
import logging
import socket
import os
import requests
import aiohttp
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from llm import LiteLLMClient
from data_loader import DataLoader
import base64

class WorkerMode:
    def __init__(self, agent_id, broker_url, core_url=None, topic=None, result_topic=None):
        self.agent_id = agent_id
        self.broker_url = broker_url
        self.core_url = core_url or "http://axon-core:8000"
        self.litellm_url = os.getenv("AXON_LITELLM_URL", "http://localhost:4000")
        self.litellm_key = os.getenv("AXON_LITELLM_KEY", "")
        self.topic = topic or "jobs-heavy"
        self.result_topic = result_topic or "jobs-results"
        self.hostname = socket.gethostname()
        self.producer = None
        self.llm = LiteLLMClient(self.litellm_url, self.litellm_key)
        self.data_loader = DataLoader()

    async def send_heartbeat(self):
        """Periodically send heartbeat to Core via Kafka"""
        while True:
            try:
                payload = {
                    "id": self.agent_id,
                    "os": "linux",
                    "hostname": self.hostname,
                    "status": "IDLE", # TODO: Update based on actual load
                    "mode": "worker"
                }
                
                if self.producer:
                    # Send to Kafka
                    await self.producer.send_and_wait("system-heartbeats", json.dumps(payload).encode('utf-8'))
                else:
                    # Fallback HTTP if producer not ready (rare in worker)
                    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=2)) as session:
                        await session.post(f"{self.core_url}/heartbeat", json=payload)
                        
            except Exception as e:
                # print(f"[{self.agent_id}] Heartbeat failed: {e}")
                pass 
            
            await asyncio.sleep(5)

    async def execute_job(self, job_data):
        """Simulate job execution and report result"""
        job_id = job_data.get("id", "unknown")
        job_type = job_data.get("type", "generic")
        payload = job_data.get("payload", {})
        
        print(f"[{self.agent_id}] 🔨 Executing Job {job_id} ({job_type})...")
        
        result = None
        
        # Hydrate Data (S3/URL)
        file_bytes = await self.data_loader.fetch(payload)
        
        # --- JOB EXECUTION LOGIC ---
        model_target = job_data.get("model_target")
        if not model_target:
            result = "Error: model_target missing from job payload"
        elif job_type == "JOB_VIDEO":
            prompt = payload.get("prompt", "Generate a video")
            if file_bytes:
                print(f"[{self.agent_id}] 🎬 Loaded {len(file_bytes)} bytes for rendering context")
            print(f"[{self.agent_id}] 🎬 Generating Video ({model_target})...")
            result = await self.llm.generate_video(prompt, model=model_target)
            
        elif job_type == "JOB_CODE":
            prompt = payload.get("prompt", "Write Hello World")
            print(f"[{self.agent_id}] 🦙 Generating Code ({model_target})...")
            result = await self.llm.generate(prompt, model=model_target)
            
        elif job_type == "JOB_VISION":
            print(f"[{self.agent_id}] 👁️ Analyzing Image ({model_target})...")
            # Prefer hydrated data, fallback to payload image
            image_b64 = None
            if file_bytes:
                image_b64 = base64.b64encode(file_bytes).decode('utf-8')
            else:
                image_b64 = payload.get("image")
            
            prompt = payload.get("prompt", "Describe this image")
            
            if image_b64:
                result = await self.llm.analyze_image(image_b64, prompt, model=model_target)
            else:
                result = "Error: No image provided in payload or failed to fetch"
                
        else:
            prompt = payload.get("prompt", "Process this request")
            print(f"[{self.agent_id}] 📝 Processing Text ({model_target})...")
            result = await self.llm.generate(prompt, model=model_target)
            
        print(f"[{self.agent_id}] ✅ Job {job_id} Complete!")
        # Truncate result for logging
        log_result = (result[:50] + '...') if len(str(result)) > 50 else result
        print(f"[{self.agent_id}] Result: {log_result}")
        
        # Post result to results topic
        if self.producer:
            try:
                message = {
                    "job_id": job_id,
                    "status": "completed",
                    "result": result,
                    "worker_id": self.agent_id
                }
                await self.producer.send_and_wait(self.result_topic, json.dumps(message).encode('utf-8'))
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
