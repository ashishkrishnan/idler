# Integration Tests

This directory contains end-to-end tests that verify the full system loop.

## Prerequisites

1.  **Docker Environment**:
    *   On Linux: Standard Docker Engine.
    *   On macOS: **Colima** is recommended for CLI environments.
        ```bash
        brew install colima docker docker-compose
        colima start --cpu 2 --memory 4
        ```

2.  **Python Dependencies**:
    The integration tests require `docker`, `requests`, and `pytest`.
    ```bash
    pip install docker requests pytest
    ```

## Running Tests

The test suite will **automatically spin up and tear down** the necessary test infrastructure (mock Redpanda, mock LiteLLM proxy, Axon Core, and Agents) using the `docker-compose.test.yml` file. You do *not* need to start the stack manually.

1.  Activate your virtual environment and ensure dependencies are installed:
    ```bash
    source .venv/bin/activate
    pip install -r test-requirements.txt
    ```

2.  Run the integration suite:
    
    *   **macOS (Colima / Docker Desktop):** You must export the socket path so the Python `docker` SDK can control the containers.
        ```bash
        export DOCKER_HOST="unix://${HOME}/.colima/default/docker.sock"
        # Or for Docker Desktop: export DOCKER_HOST="unix://${HOME}/.docker/run/docker.sock"
        
        pytest tests/integration/test_system.py -v
        ```
    
    *   **Standard Linux Docker:**
        ```bash
        pytest tests/integration/test_system.py -v
        ```

## What is Tested?

*   **Reporter Gaming State:** Verifies the reporter agent properly detects gaming mode and updates its heartbeat status.
*   **Edge Node Reporting:** Verifies the lightweight edge node successfully registers with the core.
*   **Worker Job Lifecycle (LiteLLM Integration):** End-to-end test simulating a job submission, core model discovery via the LiteLLM proxy, Redpanda queueing, and worker execution.
*   **Data Loader (URL):** Tests the agent's ability to fetch external payloads (like images) before passing them to the LLM.
*   **Job Templates:** Verifies predefined templates from `templates.json` are correctly expanded and executed.
