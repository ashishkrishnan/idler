from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from pydantic_settings import BaseSettings
import json
import os
from contextlib import asynccontextmanager
from typing import Dict, Optional, Any
import time
from aiokafka import AIOKafkaProducer
import asyncio
import requests
from cloud import CloudAdapter

class Settings(BaseSettings):
    policies: dict
    routing_rules: dict
    topics: dict = {"COMPUTE_HEAVY": "jobs-heavy", "COMPUTE_EDGE": "jobs-edge", "RESULTS": "jobs-results"}
    slack_webhook: Optional[str] = None

    @classmethod
    def load(cls):
        try:
            with open("settings.json", "r") as f:
                data = json.load(f)
            return cls(**data)
        except FileNotFoundError:
            # Fallback default configuration
            return cls(
                policies={"global_cloud_offload": False},
                routing_rules={}
            )

settings = Settings.load()

# In-memory node registry
node_registry: Dict[str, dict] = {}

# Cloud Adapter
cloud_adapter = CloudAdapter()

# Kafka Producer
producer: Optional[AIOKafkaProducer] = None
REDPANDA_BROKERS = os.getenv("AXON_REDPANDA_BROKERS", "localhost:9092")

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
            print("AXON Core: Connected to Redpanda!")
            connected = True
            break
        except Exception as e:
            print(f"AXON Core: Connection failed ({e}), retrying in 5s...")
            await asyncio.sleep(5)
    
    if not connected:
        print("AXON Core: Failed to connect to Redpanda after retries. Operating in degraded mode.")
        producer = None
            
    yield
    
    # Shutdown: Disconnect
    if producer:
        await producer.stop()
    print("AXON Core: Shutting down...")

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

@app.post("/heartbeat")
async def receive_heartbeat(heartbeat: HeartbeatModel):
    node_registry[heartbeat.id] = heartbeat.dict()
    node_registry[heartbeat.id]['last_seen'] = time.time()
    return {"status": "acknowledged"}

@app.post("/submit")
async def submit_job(job_type: str, payload: dict):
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
            # No cloud fallback, just queue it anyway or error?
            # Architecture says: "Implicit Fallback: Queue"
            target_topic = settings.topics.get("COMPUTE_HEAVY", "jobs-heavy")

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

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
