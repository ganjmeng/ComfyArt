"""Quote and Cancel the new prompt through the real archived app harness."""
import case_fixture
import quote_replay_base as prior
from prompt_contract import PROMPT_SHA, install
from quote_replay_base import app_url, local_agent, mock_ws, ws_forward  # noqa: F401


async def test_structured_board_quote_cancel(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    install(monkeypatch, case_fixture)
    monkeypatch.setattr(prior, "PROMPT_SHA", PROMPT_SHA)
    await prior.test_morning_one_quote_cancel(app_url, mock_ws, local_agent, ws_forward, monkeypatch)
