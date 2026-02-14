# Integration Tests

This directory contains end-to-end tests that verify the full system loop.

## Prerequisites

1.  **Docker Desktop** must be installed and running.
2.  `docker-compose` must be available in your PATH.
3.  The Python environment must have `docker`, `requests`, and `pytest` installed.

## Running Tests

1.  Start the stack:
    ```bash
    docker-compose up -d --build
    ```

2.  Run the integration suite:
    ```bash
    pytest tests/integration/test_system.py
    ```

## What is Tested?

*   **Worker Registration:** Waits for `axon-worker` to send a heartbeat and appear in `/nodes`.
*   **Job Routing:** Submits a `JOB_CODE` and verifies it is routed to the local `jobs-heavy` topic (not Cloud).
*   **Execution:** Verifies the worker logs a "Job Complete" message.
