"""Generic webhook notifier."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse


class NotificationError(Exception):
    """Webhook notification failure."""


def load_dotenv_if_present(
    dotenv_path: Optional[Path] = None,
) -> None:
    """Load .env pairs without override."""
    target = dotenv_path or (Path.cwd() / ".env")
    if not target.is_file():
        return
    text = target.read_text(encoding="utf-8")
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def resolve_webhook_url(
    cli_url: Optional[str],
) -> Optional[str]:
    """Resolve URL from CLI, env, or .env."""
    if cli_url and cli_url.strip():
        return cli_url.strip()
    load_dotenv_if_present()
    url = os.getenv("WILDFIRE_WEBHOOK_URL", "")
    return url.strip() or None


def build_payload(
    webhook_url: str, title: str, message: str
) -> tuple[bytes, str]:
    """Build payload bytes and content type."""
    parsed = urlparse(webhook_url)
    host = (parsed.hostname or "").lower()
    if "discord.com" in host or "discordapp.com" in host:
        body: dict[str, Any] = {
            "content": f"**{title}**\n{message}"
        }
        raw = json.dumps(body, ensure_ascii=False)
        return raw.encode("utf-8"), "application/json"
    if "slack.com" in host:
        body = {"text": f"*{title}*\n{message}"}
        raw = json.dumps(body, ensure_ascii=False)
        return raw.encode("utf-8"), "application/json"
    if "ntfy.sh" in host:
        return (
            message.encode("utf-8"),
            "text/plain; charset=utf-8",
        )
    body = {"title": title, "message": message}
    raw = json.dumps(body, ensure_ascii=False)
    return raw.encode("utf-8"), "application/json"


def _to_ascii_title(title: str) -> str:
    """Extract ASCII title for HTTP headers."""
    enc = title.encode("ascii", errors="ignore")
    return enc.decode("ascii").strip() or "Wildfire Alert"


def redact_webhook_url(webhook_url: str) -> str:
    """Return a log-safe URL with credentials, path, and query redacted."""
    parsed = urlparse(webhook_url)
    if parsed.scheme in ("http", "https") and parsed.hostname:
        try:
            port = f":{parsed.port}" if parsed.port else ""
        except ValueError:
            port = ""
        return f"{parsed.scheme}://{parsed.hostname}{port}/***"
    return "<redacted>"


def _sanitize_error_detail(detail: str, webhook_url: str) -> str:
    """Replace raw webhook URL occurrences in error detail text."""
    redacted = redact_webhook_url(webhook_url)
    if webhook_url:
        return detail.replace(webhook_url, redacted)
    return detail


def send_webhook(
    webhook_url: str,
    title: str,
    message: str,
    timeout: float = 10.0,
) -> None:
    """POST alert payload to webhook URL."""
    parsed = urlparse(webhook_url)
    ok_scheme = parsed.scheme in ("http", "https")
    if not ok_scheme or not parsed.netloc:
        raise NotificationError(
            "Invalid webhook URL (expected http:// or https:// with host)"
        )
    payload, ctype = build_payload(
        webhook_url, title, message
    )
    headers = {
        "Content-Type": ctype,
        "User-Agent": "wildfire-alert/0.1.0",
    }
    host = (parsed.hostname or "").lower()
    if "ntfy.sh" in host:
        headers["Title"] = _to_ascii_title(title)
    req = urllib.request.Request(
        webhook_url,
        data=payload,
        headers=headers,
        method="POST",
    )
    redacted_url = redact_webhook_url(webhook_url)
    try:
        with urllib.request.urlopen(
            req, timeout=timeout
        ) as resp:
            status = getattr(resp, "status", 200)
            if status >= 400:
                raise NotificationError(
                    f"Webhook HTTP error {status} ({redacted_url})"
                )
    except urllib.error.HTTPError as exc:
        raise NotificationError(
            f"Webhook HTTP error {exc.code} ({redacted_url})"
        ) from None
    except urllib.error.URLError as exc:
        reason = _sanitize_error_detail(str(exc.reason), webhook_url)
        raise NotificationError(
            f"Webhook failed ({redacted_url}): {reason}"
        ) from None
