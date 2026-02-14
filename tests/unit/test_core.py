import pytest
from fastapi.testclient import TestClient
import time

# Import app from axon-core/main.py
# The sys.path is updated in conftest.py, but we need to ensure it's picked up here.
# We might need to rely on conftest running first, but imports happen at top level.
# Safer to import inside functions or use a fixture that returns the app, 
# but for simplicity let's assume conftest runs or we add path here too.

import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "../axon-core")))

from main import app, node_registry

client = TestClient(app)

def test_root():
    response = client.get("/")
    assert response.status_code == 200
    assert response.json() == {"status": "online", "system": "AXON Orchestrator"}

def test_heartbeat():
    payload = {
        "id": "agent-test",
        "os": "linux",
        "hostname": "test-box",
        "status": "IDLE",
        "mode": "worker"
    }
    response = client.post("/heartbeat", json=payload)
    assert response.status_code == 200
    
    # Verify registry update
    assert "agent-test" in node_registry
    assert node_registry["agent-test"]["mode"] == "worker"

def test_submit_job_local_preferred(mock_producer, mocker):
    # 1. Setup Active Worker in Registry
    node_registry["agent-heavy"] = {
        "mode": "worker", 
        "last_seen": time.time(),
        "status": "IDLE"
    }
    
    # 2. Patch settings to prefer heavy
    mocker.patch("main.settings.routing_rules", {
        "video": {"preferred": "COMPUTE_HEAVY", "fallback": []}
    })

    # 3. Submit Job
    # We use a context manager to ensure lifespan (startup/shutdown) runs
    with TestClient(app) as local_client:
        response = local_client.post("/submit?job_type=video", json={"file": "test.mp4"})
    
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "queued"
    assert data["target_topic"] == "jobs-heavy"
    
    # 4. Verify Producer Call
    # The mock_producer fixture returns the *instance* that was created.
    # Since we patched the Class, the instance created in lifespan should be the return_value of the class mock.
    # mock_producer is the instance.
    mock_producer.send_and_wait.assert_called_once()

def test_submit_job_cloud_fallback(mock_cloud, mocker):
    # 1. Ensure No Active Workers
    node_registry.clear()
    
    # 2. Patch settings for fallback
    mocker.patch("main.settings.routing_rules", {
        "code": {"preferred": "COMPUTE_HEAVY", "fallback": ["COMPUTE_CLOUD"]}
    })
    
    # 3. Submit Job
    with TestClient(app) as local_client:
        response = local_client.post("/submit?job_type=code", json={"prompt": "Write code"})
        
    assert response.status_code == 200
    data = response.json()
    assert data["executor"] == "COMPUTE_CLOUD"
    assert "Simulated Cloud Response" in str(data["result"])
