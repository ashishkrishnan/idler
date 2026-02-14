import sys
import os
import pytest
from unittest.mock import MagicMock, AsyncMock

# Add src directories to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "../axon-core")))
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "../axon-agent")))

# Import main so we can patch the instance
import main

@pytest.fixture
def mock_settings(mocker):
    mocker.patch("main.Settings.load", return_value=MagicMock(
        policies={"global_cloud_offload": False},
        routing_rules={
            "code": {"preferred": "COMPUTE_HEAVY", "fallback": ["COMPUTE_CLOUD"]},
            "video": {"preferred": "COMPUTE_HEAVY", "fallback": []}
        },
        slack_webhook=None
    ))

@pytest.fixture(autouse=True)
def mock_producer(mocker):
    # Patch main.AIOKafkaProducer to replace the class used in main.py
    # autouse=True ensures we never try to connect to real Redpanda during tests
    mock = mocker.patch("main.AIOKafkaProducer", autospec=True)
    instance = mock.return_value
    instance.start = AsyncMock()
    instance.stop = AsyncMock()
    instance.send_and_wait = AsyncMock()
    return instance

@pytest.fixture
def mock_cloud(mocker):
    # Patch the generic generate method on the *instance* in main
    mock_generate = AsyncMock(return_value={"content": "Simulated Cloud Response"})
    mocker.patch.object(main.cloud_adapter, "generate", side_effect=mock_generate)
    return main.cloud_adapter
