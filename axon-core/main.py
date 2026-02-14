from fastapi import FastAPI, HTTPException
from pydantic_settings import BaseSettings
import json
from contextlib import asynccontextmanager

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

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: Connect to Redpanda (placeholder)
    print("AXON Core: Starting up...")
    yield
    # Shutdown: Disconnect
    print("AXON Core: Shutting down...")

app = FastAPI(title="AXON Core", lifespan=lifespan)

@app.get("/")
async def root():
    return {"status": "online", "system": "AXON Orchestrator"}

@app.get("/config")
async def get_config():
    return settings.model_dump()

@app.post("/submit")
async def submit_job(job_type: str, payload: dict):
    # Placeholder for job submission logic
    # Will integrate routing logic and Redpanda producer here
    return {"status": "queued", "job_type": job_type}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
