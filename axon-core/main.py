from fastapi import FastAPI, HTTPException, Query, Body
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings
import json
import os
from contextlib import asynccontextmanager
from typing import Dict, Optional, Any
import time
import sys
sys.path.append("/app/axon-trigger") # Ensure trigger is importable in Docker

from aiokafka import AIOKafkaProducer, AIOKafkaConsumer
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
import asyncio
import requests
import aiohttp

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
    llm_routing: dict = {}
    templates: dict = {}
    slack_webhook: Optional[str] = None

    @classmethod
    def load(cls):
        try:
            # Load main settings
            with open("settings.json", "r") as f:
                data = json.load(f)
            
            # Load templates
            template_paths = ["/app/templates.json", "templates.json"]
            for path in template_paths:
                if os.path.exists(path):
                    with open(path, "r") as f:
                        data["templates"] = json.load(f)
                    break
            
            # Load shared topic config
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


# Kafka Producer
producer: Optional[AIOKafkaProducer] = None
REDPANDA_BROKERS = os.getenv("AXON_REDPANDA_BROKERS", "localhost:9092")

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
            except Exception as e:
                print(f"Error processing heartbeat: {e}")
    except asyncio.CancelledError:
        print("Heartbeat consumer stopping...")
    except Exception as e:
        print(f"Heartbeat consumer crashed: {e}")
    finally:
        await consumer.stop()


async def discover_model_for_job(job_type: str) -> str:
    llm_routing = settings.model_dump().get("llm_routing", {})
    
    # 1. Check manual mapping
    manual_mapping = llm_routing.get("manual_mapping", {})
    if job_type in manual_mapping:
        return manual_mapping[job_type]
        
    litellm_url = os.getenv("AXON_LITELLM_URL", llm_routing.get("litellm_url"))
    if not litellm_url:
        raise HTTPException(status_code=500, detail="LiteLLM URL not configured")
        
    api_key = os.getenv("AXON_LITELLM_KEY", "")
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    
    # 2. Fetch models
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(f"{litellm_url}/v1/models", headers=headers, timeout=5) as response:
                if response.status != 200:
                    raise Exception(f"LiteLLM returned {response.status}")
                data = await response.json()
                models = [m.get("id") for m in data.get("data", [])]
    except Exception as e:
        print(f"Warning: Failed to fetch models from LiteLLM: {e}")
        models = []

    # 3. Apply Heuristics
    job_models = []
    job_type_lower = job_type.lower() if job_type else ""
    for m in models:
        m_lower = m.lower()
        if "vision" in job_type_lower:
            if any(k in m_lower for k in ["vision", "llava", "gpt-4o", "claude-3-5-sonnet"]):
                job_models.append(m)
        elif "code" in job_type_lower:
            if any(k in m_lower for k in ["coder", "starcoder", "llama3", "gpt-4", "claude"]):
                job_models.append(m)
        elif "video" in job_type_lower:
            if any(k in m_lower for k in ["video", "sora", "luma"]):
                job_models.append(m)
        else: # TEXT
            if any(k in m_lower for k in ["mistral", "gemma", "llama", "gpt-3.5", "gpt-4"]):
                job_models.append(m)
                
    if not job_models and models:
        # If heuristics fail but models exist, just pick the first one as fallback
        job_models = models

    # 4. Filter & Select
    local_models = [m for m in job_models if m.startswith("ollama/")]
    if local_models:
        return local_models[0]
        
    allow_cloud = llm_routing.get("allow_cloud_fallback", False)
    if allow_cloud and job_models:
        return job_models[0]
        
    raise HTTPException(status_code=400, detail=f"No suitable models available for job type {job_type}")

app = FastAPI(
    title="AXON Core", 
    description="Distributed AI Job Orchestrator for Home Labs",
    version="1.0.0",
    lifespan=lifespan
)

class HeartbeatModel(BaseModel):
    id: str
    os: str
    hostname: str
    status: str
    mode: Optional[str] = "unknown"
    stats: Optional[Dict[str, Any]] = None

class JobResponse(BaseModel):
    status: str
    job_id: str
    target_topic: Optional[str] = None
    executor: Optional[str] = None
    result: Optional[Any] = None

@app.get("/", summary="System Health", tags=["System"])
async def root():
    return {"status": "online", "system": "AXON Orchestrator"}

@app.get("/config", summary="Get Configuration", tags=["System"])
async def get_config():
    return settings.model_dump()

@app.get("/nodes", summary="List Active Nodes", tags=["System"])
async def get_nodes():
    """List all agents currently sending heartbeats."""
    current_time = time.time()
    active_nodes = {
        k: v for k, v in node_registry.items() 
        if current_time - v['last_seen'] < 60
    }
    return active_nodes

@app.post("/heartbeat", include_in_schema=False)
async def receive_heartbeat(heartbeat: HeartbeatModel):
    node_registry[heartbeat.id] = heartbeat.dict()
    node_registry[heartbeat.id]['last_seen'] = time.time()
    return {"status": "acknowledged"}

@app.post("/submit", response_model=JobResponse, summary="Submit Job", tags=["Jobs"])
async def submit_job(
    job_type: Optional[str] = Query(None, description="Type of job (e.g. JOB_CODE, JOB_VISION)"),
    template_id: Optional[str] = Query(None, description="Predefined template ID"),
    payload: Dict[str, Any] = Body(default={}, description="Job parameters (prompt, s3_key, etc)")
):
    """
    Submit a job for execution.
    
    - **job_type**: Required unless template_id is provided.
    - **template_id**: Loads defaults from templates.json.
    - **payload**: Merged with template payload.
    """
    try:
        # Ensure payload is a dict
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
            alert = "Messaging system unavailable"
            if settings.slack_webhook:
                requests.post(settings.slack_webhook, json={"text": f"🚨 AXON ALERT: {alert}"})
            raise HTTPException(status_code=503, detail=alert)
            
        # 1. Determine Preferred vs Fallback
        routing = settings.routing_rules.get(job_type, {})
        preferred = routing.get("preferred")
        fallback = routing.get("fallback", [])
        
        target_topic = None
        
        # Determine model target via LiteLLM discovery
        model_target = await discover_model_for_job(job_type)
        
        # 2. Check Node Availability
        preferred_available = False
        if preferred == "COMPUTE_HEAVY":
            for node in node_registry.values():
                if node.get("mode") == "worker" and time.time() - node.get("last_seen", 0) < 60:
                    preferred_available = True
                    break
        elif preferred == "COMPUTE_EDGE":
            for node in node_registry.values():
                if node.get("mode") == "edge" and time.time() - node.get("last_seen", 0) < 60:
                    preferred_available = True
                    break

        if preferred_available:
            target_topic = settings.topics.get(preferred)
            if not target_topic:
                if preferred == "COMPUTE_HEAVY": target_topic = "jobs-heavy"
                elif preferred == "COMPUTE_EDGE": target_topic = "jobs-edge"
        else:
            if AxonTrigger and preferred:
                infra_config = settings.infrastructure.get(preferred, {})
                if infra_config.get("wake_on_demand"):
                    wake_endpoint = infra_config.get("wake_endpoint")
                    if wake_endpoint:
                        try:
                            wake_params = infra_config.get("wake_params", {})
                            os_type = wake_params.pop("os", None)
                            print(f"⚡ AXON CORE: Waking {preferred} via {wake_endpoint}...")
                            trigger = AxonTrigger(
                                wake_endpoint=wake_endpoint,
                                shutdown_endpoint=infra_config.get("shutdown_endpoint"),
                                wake_params=wake_params
                            )
                            trigger.wake(os_type=os_type)
                        except Exception as e:
                            print(f"⚠️ Failed to trigger wake: {e}")
            
            if not target_topic:
                 target_topic = settings.topics.get(preferred, "jobs-heavy")

        job_id = f"job-{int(time.time())}"

        message = {
            "id": job_id,
            "type": job_type,
            "model_target": model_target,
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

    except HTTPException:
        raise
    except Exception as e:
        print(f"CRITICAL ERROR in submit_job: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Internal Error: {str(e)}")

@app.post("/schedule", summary="Schedule Job", tags=["Jobs"])
async def schedule_job(
    cron: str = Query(..., description="Cron expression (e.g. '0 9 * * *')"),
    job_type: Optional[str] = Query(None, description="Type of job"),
    template_id: Optional[str] = Query(None, description="Predefined template ID"),
    payload: Dict[str, Any] = Body(default={}, description="Job payload")
):
    """
    Schedule a recurring job using cron syntax.
    """
    try:
        job_id = f"scheduled-{template_id or job_type}-{int(time.time())}"
        
        # Define the task wrapper
        async def scheduled_task():
            print(f"⏰ Executing scheduled job: {job_id}")
            await submit_job(job_type, template_id=template_id, payload=payload)

        scheduler.add_job(scheduled_task, CronTrigger.from_crontab(cron), id=job_id)
        return {"status": "scheduled", "job_id": job_id, "cron": cron}
        
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid schedule: {e}")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
