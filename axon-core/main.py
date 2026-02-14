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

class Settings(BaseSettings):
    policies: dict
    routing_rules: dict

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
        raise HTTPException(status_code=503, detail="Messaging system unavailable")

    # Simple routing logic:
    # All compute jobs go to 'jobs-heavy' for now.
    # Future: check policies and route to specific topics or cloud.
    
    topic = "jobs-heavy"
    job_id = f"job-{int(time.time())}"
    
    message = {
        "id": job_id,
        "type": job_type,
        "payload": payload,
        "submitted_at": time.time()
    }
    
    try:
        await producer.send_and_wait(topic, json.dumps(message).encode('utf-8'))
        return {"status": "queued", "job_id": job_id, "target_topic": topic}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
