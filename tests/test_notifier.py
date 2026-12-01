"""Unit tests for the webhook notifier module."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from wildfire_alert.notifier import (
    NotificationError,
    build_payload,
    load_dotenv_if_present,
    resolve_webhook_url,
    send_webhook,
)


def test_build_payload_slack() -> None:
    """Slack URL formats payload with text field."""
    raw, ctype = build_payload(
        "https://hooks.slack.com/services/T000/B000/XXXX",
        "Alert",
        "Warning issued",
    )
    assert ctype == "application/json"
    data = json.loads(raw.decode("utf-8"))
    assert data["text"] == "*Alert*\nWarning issued"


def test_build_payload_discord() -> None:
    """Discord URL formats payload with content field."""
    raw, ctype = build_payload(
        "https://discord.com/api/webhooks/12345/abcdef",
        "Alert",
        "Warning issued",
    )
    assert ctype == "application/json"
    data = json.loads(raw.decode("utf-8"))
    assert data["content"] == "**Alert**\nWarning issued"


def test_build_payload_ntfy() -> None:
    """ntfy URL formats payload as plain text."""
    raw, ctype = build_payload(
        "https://ntfy.sh/test-topic-123",
        "Alert",
        "Warning issued",
    )
    assert ctype == "text/plain; charset=utf-8"
    assert raw.decode("utf-8") == "Warning issued"


def test_load_dotenv_and_resolve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Resolve URL from .env and give CLI argument top priority."""
    monkeypatch.delenv("WILDFIRE_WEBHOOK_URL", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        'WILDFIRE_WEBHOOK_URL="https://ntfy.sh/from-dotenv"\n',
        encoding="utf-8",
    )
    load_dotenv_if_present(env_file)
    assert resolve_webhook_url(None) == "https://ntfy.sh/from-dotenv"
    assert (
        resolve_webhook_url("https://ntfy.sh/from-cli")
        == "https://ntfy.sh/from-cli"
    )


def test_send_webhook_invalid_url() -> None:
    """Raise NotificationError for non-HTTP schemes."""
    with pytest.raises(NotificationError):
        send_webhook("ftp://invalid.example.com", "Title", "Body")
