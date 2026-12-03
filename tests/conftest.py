"""Shared pytest fixtures for wildfire-alert test suite."""

import pytest


@pytest.fixture(autouse=True)
def disable_real_webhook_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent tests from accidentally sending notifications to real webhooks."""
    monkeypatch.delenv("WILDFIRE_WEBHOOK_URL", raising=False)
