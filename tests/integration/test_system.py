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
    print("🚀 Starting Test Stack...")
    subprocess.run(
        ["docker-compose", "-f", compose_file, "up", "-d", "--build"], 
        check=True
    )
    
    # 2. Wait for services
    print("⏳ Waiting for services to stabilize...")
    time.sleep(15) 
    
    yield
    
    # Debug: Print logs if failed
    print("📜 AXON CORE LOGS:")
    subprocess.run(["docker", "logs", "integration-axon-core-1"])
    
    # 3. Teardown
    print("🧹 Tearing down Test Stack...")
    subprocess.run(
        ["docker-compose", "-f", compose_file, "down"], 
        check=True
    )

def wait_for_node(mode, timeout=30):
    """Poll Core until a node of specific mode is registered."""
    start = time.time()
    while time.time() - start < timeout:
        try:
            resp = requests.get(f"{CORE_URL}/nodes")
            nodes = resp.json()
            for node in nodes.values():
                if node.get("mode") == mode:
                    return node
        except requests.RequestException:
            pass
        time.sleep(1)
    return None

def test_reporter_gaming_state(test_stack):
    print("🧪 Testing Reporter Gaming State...")
    node = wait_for_node("reporter")
    assert node is not None, "Reporter node not found"
    
    # Verify forced gaming state
    assert node["status"] == "STATE_BATTLESTATION", f"Expected STATE_BATTLESTATION, got {node['status']}"

def test_edge_reporting(test_stack):
    print("🧪 Testing Edge Reporting...")
    node = wait_for_node("edge")
    assert node is not None, "Edge node not found"
    
    # Verify stats presence
    assert "stats" in node
    stats = node["stats"]
    assert "cpu_percent" in stats
    assert "memory_percent" in stats

def test_worker_job_lifecycle(test_stack):
    print("🧪 Testing Worker Job Execution...")
    assert wait_for_node("worker"), "Worker node not found"

    # Submit Job
    payload = {"prompt": "Integration Test"}
    resp = requests.post(f"{CORE_URL}/submit?job_type=JOB_CODE", json=payload)
    
    assert resp.status_code == 200
    job_id = resp.json()["job_id"]
    print(f"Job submitted: {job_id}")

    # Verify Execution in Logs
    client = docker.from_env()
    containers = client.containers.list()
    worker = next((c for c in containers if "axon-worker" in c.name), None)
    
    found = False
    start = time.time()
    while time.time() - start < 15:
        logs = worker.logs().decode('utf-8')
        if f"✅ Job {job_id} Complete!" in logs:
            found = True
            break
        time.sleep(1)
        
    assert found, f"Job {job_id} completion log not found"

def test_worker_url_fetch(test_stack):
    print("🧪 Testing Data Loader (URL)...")
    # Using the mock-web service inside the docker network
    test_url = "http://mock-web:8000/data.txt"
    
    resp = requests.post(f"{CORE_URL}/submit?job_type=JOB_VISION", json={"url": test_url, "prompt": "scan"})
    assert resp.status_code == 200
    job_id = resp.json()["job_id"]
    
    # Verify logs show download
    client = docker.from_env()
    containers = client.containers.list()
    worker = next((c for c in containers if "axon-worker" in c.name), None)
    
    found = False
    start = time.time()
    while time.time() - start < 15:
        logs = worker.logs().decode('utf-8')
        if f"⬇️ Downloading URL: {test_url}" in logs:
            found = True
            break
        time.sleep(1)
        
    assert found, "Data Loader failed to fetch URL"

def test_job_templates(test_stack):
    print("🧪 Testing Job Templates...")
    # Submit using the 'hello_world' template defined in templates.json
    resp = requests.post(f"{CORE_URL}/submit?template_id=hello_world")
    
    if resp.status_code != 200:
        print(f"❌ Template Job Failed: {resp.status_code} - {resp.text}")
        
    assert resp.status_code == 200
    
    # Verify it resolved to JOB_CODE and executed
    job_id = resp.json()["job_id"]
    
    client = docker.from_env()
    containers = client.containers.list()
    worker = next((c for c in containers if "axon-worker" in c.name), None)
    
    found = False
    start = time.time()
    while time.time() - start < 15:
        logs = worker.logs().decode('utf-8')
        if f"Executing Job {job_id} (JOB_CODE)" in logs:
            found = True
            break
        time.sleep(1)
        
    assert found, "Template job execution failed"
