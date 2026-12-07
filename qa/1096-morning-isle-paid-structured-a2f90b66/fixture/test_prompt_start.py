"""Loopback-only native Start checks the actual normalized submit intent."""
import case_fixture
from prompt_contract import install
from test_one_job import app_url, local_agent, mock_ws, ws_forward  # noqa: F401
import test_one_job as prior


async def test_structured_board_one_start(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    install(monkeypatch, case_fixture)
    await prior.test_one_job_stops_at_unselected_direction(app_url, mock_ws, local_agent, ws_forward, monkeypatch)
