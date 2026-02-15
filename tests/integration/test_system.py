import pytest
import requests
import time
import json
import docker
import os
import subprocess

# Configuration
CORE_URL = "http://localhost:8000"

@pytest.fixture(scope="module")
def test_stack():
    """Spin up the test stack and tear it down after."""
    compose_file = os.path.join(os.path.dirname(__file__), "docker-compose.test.yml")
    
    # 1. Start Stack
    subprocess.run(
        ["docker-compose", "-f", compose_file, "up", "-d", "--build"], 
        check=True
    )
    
    # 2. Wait for services
    time.sleep(10) # Give containers time to initialize
    
    yield
    
    # 3. Teardown
    subprocess.run(
        ["docker-compose", "-f", compose_file, "down"], 
        check=True
    )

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

def test_full_job_lifecycle(test_stack):
    # 1. Wait for Worker to be online (Heartbeat Check)
    assert wait_for_worker(), "No worker nodes found after 30s"

    # 2. Submit Job (JOB_CODE -> Preferred: Heavy)
    payload = {"prompt": "Integration Test"}
    resp = requests.post(f"{CORE_URL}/submit?job_type=JOB_CODE", json=payload)
    
    assert resp.status_code == 200
    data = resp.json()
    
    # 3. Verify Routing
    assert data["status"] == "queued"
    assert data["target_topic"] == "jobs-heavy"
    job_id = data["job_id"]
    print(f"Job submitted: {job_id}")

    # 4. Verify Execution (Logs Check)
    client = docker.from_env()
    # Find container by name prefix from compose project
    containers = client.containers.list()
    worker = next((c for c in containers if "axon-worker" in c.name), None)
    assert worker is not None
    
    found = False
    start = time.time()
    while time.time() - start < 15:
        logs = worker.logs().decode('utf-8')
        if f"✅ Job {job_id} Complete!" in logs:
            found = True
            break
        time.sleep(1)
        
    assert found, f"Job {job_id} completion log not found in worker"
