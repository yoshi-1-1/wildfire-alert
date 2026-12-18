"""Unit tests for the webhook notifier module."""

from __future__ import annotations

import json
import urllib.error
from pathlib import Path
from typing import Any

import pytest

from wildfire_alert.notifier import (
    NotificationError,
    build_payload,
    load_dotenv_if_present,
    redact_webhook_url,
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
    """Raise NotificationError for non-HTTP schemes without leaking secrets."""
    secret_token = "SUPER_SECRET_TOKEN_123"
    with pytest.raises(NotificationError) as exc_info:
        send_webhook(
            f"ftp://invalid.example.com/{secret_token}", "Title", "Body"
        )
    assert secret_token not in str(exc_info.value)


def test_redact_webhook_url() -> None:
    """Redact webhook path tokens, query strings, and credentials."""
    assert (
        redact_webhook_url(
            "https://discord.com/api/webhooks/12345/SECRET_TOKEN?wait=true"
        )
        == "https://discord.com/***"
    )
    assert (
        redact_webhook_url("https://user:pass@hooks.slack.com/services/A/B/C")
        == "https://hooks.slack.com/***"
    )
    assert redact_webhook_url("not-a-valid-url") == "<redacted>"


def test_send_webhook_redacts_url_on_http_and_url_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Do not expose webhook tokens in NotificationError or chained causes."""
    secret_token = "VERY_SECRET_DISCORD_TOKEN_XYZ"
    webhook_url = f"https://discord.com/api/webhooks/99999/{secret_token}"

    def raise_http_error(*_args: Any, **_kwargs: Any) -> Any:
        raise urllib.error.HTTPError(
            url=webhook_url,
            code=401,
            msg="Unauthorized",
            hdrs=None,  # type: ignore[arg-type]
            fp=None,
        )

    monkeypatch.setattr("urllib.request.urlopen", raise_http_error)
    with pytest.raises(NotificationError) as http_exc:
        send_webhook(webhook_url, "Title", "Body")
    assert secret_token not in str(http_exc.value)
    assert "401" in str(http_exc.value)
    assert "https://discord.com/***" in str(http_exc.value)
    assert http_exc.value.__cause__ is None

    def raise_url_error(*_args: Any, **_kwargs: Any) -> Any:
        raise urllib.error.URLError(f"connection refused for {webhook_url}")

    monkeypatch.setattr("urllib.request.urlopen", raise_url_error)
    with pytest.raises(NotificationError) as url_exc:
        send_webhook(webhook_url, "Title", "Body")
    assert secret_token not in str(url_exc.value)
    assert "https://discord.com/***" in str(url_exc.value)
    assert url_exc.value.__cause__ is None
