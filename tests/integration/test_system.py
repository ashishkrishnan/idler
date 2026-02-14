import pytest
import requests
import time
import json
import docker
import os

# Configuration (Assume default ports from docker-compose)
CORE_URL = "http://localhost:8000"
REDPANDA_BROKERS = "localhost:19092" # External listener

@pytest.fixture(scope="module")
def docker_stack():
    """Ensure docker stack is running."""
    # This is a placeholder. In a real CI, this would spin up the stack.
    # For now, we assume the user has run `docker-compose up`
    client = docker.from_env()
    containers = client.containers.list()
    
    # Check if axon-core is running
    core = next((c for c in containers if "axon-core" in c.name), None)
    if not core:
        pytest.skip("Docker stack not running. Run `docker-compose up` first.")
    
    # Check if axon-worker is running
    worker = next((c for c in containers if "axon-worker" in c.name), None)
    if not worker:
        pytest.skip("Worker container not running.")
        
    return client

def wait_for_worker(timeout=30):
    """Poll Core until a worker is registered."""
    start = time.time()
    while time.time() - start < timeout:
        try:
            resp = requests.get(f"{CORE_URL}/nodes")
            nodes = resp.json()
            # Look for any node with mode="worker"
            for node in nodes.values():
                if node.get("mode") == "worker":
                    return True
        except requests.RequestException:
            pass
        time.sleep(1)
    return False

def test_full_job_lifecycle():
    # 1. Wait for Worker to be online (Heartbeat Check)
    assert wait_for_worker(), "No worker nodes found after 30s"

    # 2. Submit Job (JOB_CODE -> Preferred: Heavy)
    payload = {"prompt": "Integration Test"}
    resp = requests.post(f"{CORE_URL}/submit?job_type=JOB_CODE", json=payload)
    
    assert resp.status_code == 200
    data = resp.json()
    
    # 3. Verify Routing
    # Since worker is online, it should queue to jobs-heavy, NOT Cloud
    assert data["status"] == "queued"
    assert data["target_topic"] == "jobs-heavy"
    job_id = data["job_id"]
    print(f"Job submitted: {job_id}")

    # 4. Verify Execution (Logs Check)
    # Since we don't have a consumer for 'jobs-results' in this test script yet,
    # we'll check the worker logs for the success message.
    client = docker.from_env()
    worker = next(c for c in client.containers.list() if "axon-worker" in c.name)
    
    found = False
    start = time.time()
    while time.time() - start < 10:
        logs = worker.logs().decode('utf-8')
        if f"✅ Job {job_id} Complete!" in logs:
            found = True
            break
        time.sleep(1)
        
    assert found, f"Job {job_id} completion log not found in worker"
