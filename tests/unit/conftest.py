import sys
import os
import pytest
from unittest.mock import MagicMock, AsyncMock

# Add src directories to path
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../"))

# Insert in reverse order of priority (last insert becomes first in path)
sys.path.insert(0, os.path.join(project_root, "axon-trigger"))
sys.path.insert(0, os.path.join(project_root, "axon-agent"))
sys.path.insert(0, os.path.join(project_root, "axon-core"))

# Import main (will load with default empty settings)
import main as main_module

# Define mock config
mock_config = MagicMock(
    policies={"global_cloud_offload": False},
    routing_rules={
        "code": {"preferred": "COMPUTE_HEAVY", "fallback": ["COMPUTE_CLOUD"]},
        "video": {"preferred": "COMPUTE_HEAVY", "fallback": []}
    },
    topics={
        "COMPUTE_HEAVY": "jobs-heavy",
        "COMPUTE_EDGE": "jobs-edge",
        "RESULTS": "jobs-results",
        "HEARTBEAT": "system-heartbeats"
    },
    infrastructure={},
    templates={},
    slack_webhook=None
)

# Overwrite the global settings object in main module
main_module.settings = mock_config

@pytest.fixture(autouse=True)
def mock_producer(mocker):
    mock = mocker.patch("main.AIOKafkaProducer", autospec=True)
    instance = mock.return_value
    instance.start = AsyncMock()
    instance.stop = AsyncMock()
    instance.send_and_wait = AsyncMock()
    return instance

@pytest.fixture
def mock_cloud(mocker):
    import main as main_module
    mock_generate = AsyncMock(return_value={"content": "Simulated Cloud Response"})
    mocker.patch.object(main_module.cloud_adapter, "generate", side_effect=mock_generate)
    return main_module.cloud_adapter
