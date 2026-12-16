import pytest

from tests.app.mcp_oauth.helpers import switch_on


@pytest.fixture()
def oauth_on(monkeypatch):
    """MCP_OAUTH_ENABLED on, with this suite's resource URL."""
    switch_on(monkeypatch)
