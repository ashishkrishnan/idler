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

1.  Start the stack:
    ```bash
    docker-compose up -d --build
    ```

2.  Run the integration suite:
    *   **macOS (Colima):** You must export the socket path.
        ```bash
        export DOCKER_HOST="unix://${HOME}/.colima/default/docker.sock"
        pytest tests/integration/test_system.py
        ```
    *   **Standard Docker:**
        ```bash
        pytest tests/integration/test_system.py
        ```

## What is Tested?

*   **Worker Registration:** Waits for `axon-worker` to send a heartbeat and appear in `/nodes`.
*   **Job Routing:** Submits a `JOB_CODE` and verifies it is routed to the local `jobs-heavy` topic (not Cloud).
*   **Execution:** Verifies the worker logs a "Job Complete" message.
