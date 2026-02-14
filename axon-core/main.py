from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from pydantic_settings import BaseSettings
import json
from contextlib import asynccontextmanager
from typing import Dict, Optional, Any
import time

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
# Format: { "agent_id": { "last_seen": timestamp, "status": "...", ... } }
node_registry: Dict[str, dict] = {}

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: Connect to Redpanda (placeholder)
    print("AXON Core: Starting up...")
    yield
    # Shutdown: Disconnect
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
    # Filter out stale nodes (> 30s)?
    current_time = time.time()
    active_nodes = {
        k: v for k, v in node_registry.items() 
        if current_time - v['last_seen'] < 60
    }
    return active_nodes

@app.post("/heartbeat")
async def receive_heartbeat(heartbeat: HeartbeatModel):
    # Update the registry
    node_registry[heartbeat.id] = heartbeat.dict()
    node_registry[heartbeat.id]['last_seen'] = time.time()
    return {"status": "acknowledged"}

@app.post("/submit")
async def submit_job(job_type: str, payload: dict):
    # Placeholder for job submission logic
    # Will integrate routing logic and Redpanda producer here
    return {"status": "queued", "job_type": job_type}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
