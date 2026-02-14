import asyncio
import json
import logging
from aiokafka import AIOKafkaConsumer

class WorkerMode:
    def __init__(self, agent_id, broker_url):
        self.agent_id = agent_id
        self.broker_url = broker_url
        self.topic = "jobs-heavy"  # Default topic for heavy compute jobs

    async def execute_job(self, job_data):
        """Simulate job execution"""
        job_id = job_data.get("id", "unknown")
        job_type = job_data.get("type", "generic")
        
        print(f"[{self.agent_id}] 🔨 Executing Job {job_id} ({job_type})...")
        
        # Simulate work based on job type
        if job_type == "JOB_VIDEO":
            await asyncio.sleep(5) # Simulate render time
        elif job_type == "JOB_CODE":
            await asyncio.sleep(2)
        elif job_type == "JOB_VISION":
            print(f"[{self.agent_id}] 👁️ Analyzing Image...")
            # Simulate vision model latency
            await asyncio.sleep(3)
            print(f"[{self.agent_id}] 👁️ Image Analysis Complete: 'A cat sitting on a keyboard'")
        else:
            await asyncio.sleep(1)
            
        print(f"[{self.agent_id}] ✅ Job {job_id} Complete!")
        # Here we would post the result back to Core/S3

    async def run_loop(self):
        print(f"[{self.agent_id}] Starting Worker Mode (Linux/Heavy)...")
        print(f"[{self.agent_id}] Connecting to Redpanda at {self.broker_url}...")

        consumer = AIOKafkaConsumer(
            self.topic,
            bootstrap_servers=self.broker_url,
            group_id=f"axon-worker-group",
            auto_offset_reset='latest'
        )

        try:
            await consumer.start()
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
