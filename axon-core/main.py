from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from pydantic_settings import BaseSettings
import json
import os
from contextlib import asynccontextmanager
from typing import Dict, Optional, Any
import time
import sys
sys.path.append("/app/axon-trigger") # Ensure trigger is importable in Docker

from aiokafka import AIOKafkaProducer, AIOKafkaConsumer
import asyncio
import requests
from cloud import CloudAdapter
try:
    from interface import AxonTrigger
except ImportError:
    # Fallback for local dev if paths aren't perfect
    AxonTrigger = None

class Settings(BaseSettings):
    policies: dict
    routing_rules: dict
    topics: dict = {} 
    infrastructure: dict = {}
    templates: dict = {}
    slack_webhook: Optional[str] = None

    @classmethod
    def load(cls):
        try:
            # Load main settings
            with open("settings.json", "r") as f:
                data = json.load(f)
            
            # Load templates
            # Try Docker volume path first, then local dev path
            template_paths = ["/app/templates.json", "templates.json"]
            for path in template_paths:
                if os.path.exists(path):
                    with open(path, "r") as f:
                        data["templates"] = json.load(f)
                    break
            
            # Load shared topic config

            # Try Docker volume path first, then local dev path
            topic_paths = ["/app/config/topics.json", "../config/topics.json", "config/topics.json"]
            topics_data = {}
            for path in topic_paths:
                if os.path.exists(path):
                    with open(path, "r") as f:
                        topics_data = json.load(f).get("topics", {})
                    break
            
            # Merge configs
            if topics_data:
                data["topics"] = topics_data
            elif "topics" not in data:
                # Default fallback if file missing
                data["topics"] = {
                    "COMPUTE_HEAVY": "jobs-heavy", 
                    "COMPUTE_EDGE": "jobs-edge", 
                    "RESULTS": "jobs-results",
                    "HEARTBEAT": "system-heartbeats"
                }

            return cls(**data)
        except FileNotFoundError:
            # Fallback default configuration
            return cls(
                policies={"global_cloud_offload": False},
                routing_rules={},
                topics={}
            )

settings = Settings.load()

# In-memory node registry
node_registry: Dict[str, dict] = {}

# Cloud Adapter
cloud_adapter = CloudAdapter()

# Kafka Producer
producer: Optional[AIOKafkaProducer] = None
REDPANDA_BROKERS = os.getenv("AXON_REDPANDA_BROKERS", "localhost:9092")

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

scheduler = AsyncIOScheduler()

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: Connect to Redpanda
    global producer
    
    # Wait for Redpanda to be ready (rudimentary check)
    brokers = REDPANDA_BROKERS
    if "axon-core" in os.getenv("HOSTNAME", ""):
        # We are likely in docker, maybe need a small delay
        await asyncio.sleep(5)
        
    print(f"AXON Core: Connecting to Redpanda at {brokers}...")
    producer = AIOKafkaProducer(bootstrap_servers=brokers)
    
    # Retry logic for startup (container race conditions)
    connected = False
    for i in range(5):
        try:
            await producer.start()
            print("AXON Core: Producer Connected!")
            connected = True
            break
        except Exception as e:
            print(f"AXON Core: Connection failed ({e}), retrying in 5s...")
            await asyncio.sleep(5)
    
    if not connected:
        print("AXON Core: Failed to connect Producer. Operating in degraded mode.")
        producer = None
    
    # Start Heartbeat Consumer Task
    consumer_task = asyncio.create_task(consume_heartbeats())
    
    # Start Scheduler
    scheduler.start()
    print("AXON Core: Job Scheduler Started")
            
    yield
    
    # Shutdown
    scheduler.shutdown()
    consumer_task.cancel()
    try:
        await consumer_task
    except asyncio.CancelledError:
        pass
        
    if producer:
        await producer.stop()
    print("AXON Core: Shutting down...")

async def consume_heartbeats():
    """Background task to consume system heartbeats"""
    consumer = AIOKafkaConsumer(
        settings.topics["HEARTBEAT"],
        bootstrap_servers=REDPANDA_BROKERS,
        group_id="axon-core-registry",
        auto_offset_reset='latest'
    )
    try:
        await consumer.start()
        print("AXON Core: Heartbeat Consumer Started")
        async for msg in consumer:
            try:
                payload = json.loads(msg.value.decode('utf-8'))
                agent_id = payload.get("id")
                if agent_id:
                    node_registry[agent_id] = payload
                    node_registry[agent_id]['last_seen'] = time.time()
                    # print(f"❤️ Heartbeat from {agent_id}") # Debug only
            except Exception as e:
                print(f"Error processing heartbeat: {e}")
    except asyncio.CancelledError:
        print("Heartbeat consumer stopping...")
    except Exception as e:
        print(f"Heartbeat consumer crashed: {e}")
    finally:
        await consumer.stop()

app = FastAPI(title="AXON Core", lifespan=lifespan)

class HeartbeatModel(BaseModel):
    id: str
    os: str
    hostname: str
    status: str
    mode: Optional[str] = "unknown"
    stats: Optional[Dict[str, Any]] = None

@app.get("/")
async def root():
    return {"status": "online", "system": "AXON Orchestrator"}

@app.get("/config")
async def get_config():
    return settings.model_dump()

@app.get("/nodes")
async def get_nodes():
    current_time = time.time()
    active_nodes = {
        k: v for k, v in node_registry.items() 
        if current_time - v['last_seen'] < 60
    }
    return active_nodes

# Legacy endpoint - keeping it for now until full agent migration, but logic is duplicated
@app.post("/heartbeat")
async def receive_heartbeat(heartbeat: HeartbeatModel):
    node_registry[heartbeat.id] = heartbeat.dict()
    node_registry[heartbeat.id]['last_seen'] = time.time()
    return {"status": "acknowledged"}

@app.post("/submit")
async def submit_job(job_type: str = None, payload: dict = {}, template_id: str = None):
    # Ensure payload is a dict (FastAPI might pass None if body is missing/null)
    if payload is None:
        payload = {}

    # 1. Load Template (if any)
    if template_id:
        template = settings.templates.get(template_id)
        if not template:
            raise HTTPException(status_code=404, detail=f"Template '{template_id}' not found")
        
        # Merge Template Data
        job_type = job_type or template.get("job_type")
        
        # Merge payload
        base_payload = template.get("payload", {})
        if isinstance(base_payload, dict):
            base_payload = base_payload.copy()
            if payload:
                base_payload.update(payload)
            payload = base_payload

    if not job_type:
        raise HTTPException(status_code=400, detail="job_type is required (or a valid template_id)")


    if not producer:
        # If Kafka is down, force cloud fallback if allowed?
        # For now, stick to original logic: error if messaging unavailable
        pass

    # 1. Determine Preferred vs Fallback
    routing = settings.routing_rules.get(job_type, {})
    preferred = routing.get("preferred")
    fallback = routing.get("fallback", [])
    
    target_topic = None
    use_cloud = False
    
    # 2. Check Node Availability for Preferred
    # Mapping: COMPUTE_HEAVY -> mode="worker", COMPUTE_EDGE -> mode="edge"
    # This is a simplification. Real world would use tags.
    preferred_available = False
    if preferred == "COMPUTE_HEAVY":
        # Check if any worker is online
        for node in node_registry.values():
            if node.get("mode") == "worker" and time.time() - node.get("last_seen", 0) < 60:
                preferred_available = True
                break
    elif preferred == "COMPUTE_EDGE":
        for node in node_registry.values():
            if node.get("mode") == "edge" and time.time() - node.get("last_seen", 0) < 60:
                preferred_available = True
                break
                
    # 3. Decision Logic
    if preferred_available:
        # Resolve topic from settings
        target_topic = settings.topics.get(preferred)
        
        # Fallback for hardcoded defaults if config is missing
        if not target_topic:
            if preferred == "COMPUTE_HEAVY":
                target_topic = "jobs-heavy"
            elif preferred == "COMPUTE_EDGE":
                target_topic = "jobs-edge"
    else:
        # Preferred failed, check fallback
        if "COMPUTE_CLOUD" in fallback:
            use_cloud = True
        else:
            # Attempt Wake-on-LAN / Sparkplug if configured
            if AxonTrigger and preferred:
                infra_config = settings.infrastructure.get(preferred, {})
                
                if infra_config.get("wake_on_demand"):
                    # Resolve Wake URL (Must be explicit in infrastructure config)
                    wake_url = infra_config.get("wake_url")
                    
                    if wake_url:
                        try:
                            # Resolve Params
                            wake_params = infra_config.get("wake_params", {"os": "ubuntu"})
                            os_type = wake_params.get("os")
                            
                            print(f"⚡ AXON CORE: Waking {preferred} via {wake_url} ({wake_params})...")
                            trigger = AxonTrigger(wake_url)
                            trigger.wake(os_type=os_type)
                        except Exception as e:
                            print(f"⚠️ Failed to trigger wake: {e}")
                    else:
                        print(f"⚠️ Wake requested for {preferred} but no 'wake_url' configured.")

            # Queue message anyway (Implicit Fallback)
            # Resolve target topic again in case preferred logic missed it
            if not target_topic:
                 target_topic = settings.topics.get(preferred, "jobs-heavy")

    job_id = f"job-{int(time.time())}"

    # 4. Execution
    if use_cloud:
        try:
            # We assume payload has 'prompt' for now
            prompt = payload.get("prompt", "Describe this.")
            result = await cloud_adapter.generate("openai", prompt)
            return {
                "status": "completed", 
                "job_id": job_id, 
                "executor": "COMPUTE_CLOUD",
                "result": result
            }
        except Exception as e:
            alert = f"Cloud execution failed: {e}"
            print(alert)
            if settings.slack_webhook:
                requests.post(settings.slack_webhook, json={"text": alert})
            raise HTTPException(status_code=500, detail=alert)

    if not producer:
        alert = "Messaging system unavailable"
        if settings.slack_webhook:
            requests.post(settings.slack_webhook, json={"text": f"🚨 AXON ALERT: {alert}"})
        raise HTTPException(status_code=503, detail=alert)
        
    message = {
        "id": job_id,
        "type": job_type,
        "payload": payload,
        "submitted_at": time.time()
    }
    
    try:
        await producer.send_and_wait(target_topic, json.dumps(message).encode('utf-8'))
        return {"status": "queued", "job_id": job_id, "target_topic": target_topic}
    except Exception as e:
        alert = f"Failed to queue job: {e}"
        if settings.slack_webhook:
            requests.post(settings.slack_webhook, json={"text": f"🚨 AXON ALERT: {alert}"})
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/schedule")
async def schedule_job(cron: str, job_type: str = None, payload: dict = {}, template_id: str = None):
    """
    Schedule a recurring job using cron syntax.
    Example cron: "0 9 * * *" (Every day at 9 AM)
    """
    try:
        job_id = f"scheduled-{template_id or job_type}-{int(time.time())}"
        
        # Define the task wrapper
        async def scheduled_task():
            print(f"⏰ Executing scheduled job: {job_id}")
            # Re-use existing submission logic
            # Note: We call submit_job directly, which is an async API handler.
            # In a real app, we'd extract the logic to a service function.
            # Here we mock the behavior or call the function if possible.
            await submit_job(job_type, payload, template_id)

        scheduler.add_job(scheduled_task, CronTrigger.from_crontab(cron), id=job_id)
        return {"status": "scheduled", "job_id": job_id, "cron": cron}
        
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid schedule: {e}")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
