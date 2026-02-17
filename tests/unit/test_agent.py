import pytest
import sys
import os
from unittest.mock import MagicMock

# Add src directories to path
# Correctly navigate to project root from tests/unit/
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(project_root, "axon-agent"))

from modes import ReporterMode, WorkerMode, EdgeMode

def test_reporter_gaming_detection(mocker):
    # Mock psutil
    mock_proc = MagicMock()
    mock_proc.info = {'name': 'steam.exe'}
    mocker.patch("psutil.process_iter", return_value=[mock_proc])
    
    agent = ReporterMode("agent-win", "http://core")
    assert agent.is_gaming() is True
    
def test_reporter_idle(mocker):
    mock_proc = MagicMock()
    mock_proc.info = {'name': 'notepad.exe'}
    mocker.patch("psutil.process_iter", return_value=[mock_proc])
    
    agent = ReporterMode("agent-win", "http://core")
    assert agent.is_gaming() is False

@pytest.mark.asyncio
async def test_worker_execution(mocker):
    agent = WorkerMode("agent-linux", "kafka:9092")
    
    # Mock sleep to speed up test
    mocker.patch("asyncio.sleep", return_value=None)
    
    # Test VISION job logic
    job = {"id": "1", "type": "JOB_VISION", "payload": {}}
    
    # This should print logs but not error
    await agent.execute_job(job)
    # Implicitly if no exception raised, it passed. 
    # Better to mock print or verify internal state if any.
    
    # Test CODE job logic
    job = {"id": "2", "type": "JOB_CODE", "payload": {}}
    await agent.execute_job(job)

def test_edge_stats(mocker):
    mocker.patch("psutil.cpu_percent", return_value=15.5)
    mocker.patch("psutil.virtual_memory", return_value=MagicMock(percent=42.0))
    # Mock temp (trickier as it depends on platform)
    mocker.patch("modes.edge.EdgeMode.get_temp", return_value=55.0)
    
    agent = EdgeMode("agent-pi", "http://core")
    stats = agent.get_stats()
    
    assert stats["cpu_percent"] == 15.5
    assert stats["memory_percent"] == 42.0
    assert stats["temp"] == 55.0
