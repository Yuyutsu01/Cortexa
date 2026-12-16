"""Channel Delivery Adapters.

Each adapter delivers an approved outbound message (or a CRM event) through one
integration type. Adapters raise :class:`DeliveryError`; ``permanent=True`` means
retrying cannot help (bad address, rejected credentials, 4xx), otherwise the
runtime retries with backoff.
"""

import asyncio
import json
import smtplib
from email.message import EmailMessage
from typing import Any

import httpx

from app.core.config import get_settings
from app.domain.enums import Channel, IntegrationType
from app.integrations.signing import sign
from app.models.integration import Integration, OutboundMessage

SECRET_CONFIG_KEYS = frozenset({"password", "webhook_url", "url", "token", "api_key"})

# Config keys each integration type requires.
REQUIRED_CONFIG: dict[IntegrationType, tuple[str, ...]] = {
    IntegrationType.INBOUND_WEBHOOK: (),
    IntegrationType.SANDBOX: (),
    IntegrationType.SLACK: ("webhook_url",),
    IntegrationType.EMAIL_SMTP: ("host", "from_address"),
    IntegrationType.OUTBOUND_WEBHOOK: ("url",),
    IntegrationType.CRM_WEBHOOK: ("url",),
}

# Which integration types can deliver which channel.
CHANNEL_INTEGRATIONS: dict[Channel, tuple[IntegrationType, ...]] = {
    Channel.EMAIL: (IntegrationType.EMAIL_SMTP, IntegrationType.SANDBOX),
    Channel.SLACK: (IntegrationType.SLACK, IntegrationType.SANDBOX),
    Channel.WEBHOOK: (IntegrationType.OUTBOUND_WEBHOOK, IntegrationType.SANDBOX),
}


class DeliveryError(Exception):
    def __init__(self, message: str, permanent: bool = False) -> None:
        super().__init__(message)
        self.permanent = permanent


def mask_config(config: dict[str, Any]) -> dict[str, Any]:
    """Hide secret values for API responses."""
    masked: dict[str, Any] = {}
    for key, value in (config or {}).items():
        if key in SECRET_CONFIG_KEYS and value:
            text = str(value)
            masked[key] = f"…{text[-4:]}" if len(text) > 8 else "••••"
        else:
            masked[key] = value
    return masked


def message_payload(message: OutboundMessage) -> dict[str, Any]:
    return {
        "id": str(message.id),
        "lead_id": str(message.lead_id) if message.lead_id else None,
        "channel": Channel(message.channel).value,
        "to": message.to_address,
        "subject": message.subject,
        "body": message.body,
        "purpose": message.purpose,
    }


async def post_signed_json(integration: Integration, payload: dict[str, Any]) -> dict[str, Any]:
    url = integration.config.get("url") or integration.config.get("webhook_url")
    if not url:
        raise DeliveryError("Integration has no URL configured", permanent=True)
    body = json.dumps(payload, default=str, separators=(",", ":")).encode()
    headers = {"Content-Type": "application/json", "User-Agent": "Cortexa-Webhooks/1.0"}
    headers |= sign(integration.signing_secret, body)
    try:
        async with httpx.AsyncClient(
            timeout=get_settings().OUTBOUND_HTTP_TIMEOUT_SECONDS
        ) as client:
            response = await client.post(url, content=body, headers=headers)
    except httpx.HTTPError as exc:
        raise DeliveryError(f"Network error: {exc}") from exc
    if response.status_code == 429 or response.status_code >= 500:
        raise DeliveryError(f"Endpoint returned HTTP {response.status_code}")
    if response.status_code >= 400:
        raise DeliveryError(
            f"Endpoint rejected the request (HTTP {response.status_code})", permanent=True
        )
    return {"http_status": response.status_code}


async def _deliver_slack(integration: Integration, message: OutboundMessage) -> dict[str, Any]:
    url = integration.config.get("webhook_url")
    if not url:
        raise DeliveryError("Slack webhook URL not configured", permanent=True)
    text = f"*{message.subject}*\n{message.body}" if message.subject else message.body
    try:
        async with httpx.AsyncClient(
            timeout=get_settings().OUTBOUND_HTTP_TIMEOUT_SECONDS
        ) as client:
            response = await client.post(url, json={"text": text})
    except httpx.HTTPError as exc:
        raise DeliveryError(f"Network error: {exc}") from exc
    if response.status_code == 429 or response.status_code >= 500:
        raise DeliveryError(f"Slack returned HTTP {response.status_code}")
    if response.status_code >= 400:
        raise DeliveryError(f"Slack rejected the message: {response.text[:200]}", permanent=True)
    return {"http_status": response.status_code}


def _send_smtp(config: dict[str, Any], message: OutboundMessage) -> None:
    email = EmailMessage()
    email["From"] = config["from_address"]
    email["To"] = message.to_address or ""
    email["Subject"] = message.subject or ""
    email.set_content(message.body)
    port = int(config.get("port") or (465 if config.get("use_ssl") else 587))
    timeout = get_settings().OUTBOUND_HTTP_TIMEOUT_SECONDS
    smtp_cls = smtplib.SMTP_SSL if config.get("use_ssl") else smtplib.SMTP
    with smtp_cls(config["host"], port, timeout=timeout) as server:
        if not config.get("use_ssl") and config.get("starttls", True):
            server.starttls()
        if config.get("username"):
            server.login(config["username"], config.get("password", ""))
        server.send_message(email)


async def _deliver_email(integration: Integration, message: OutboundMessage) -> dict[str, Any]:
    if not message.to_address:
        raise DeliveryError("Message has no recipient address", permanent=True)
    try:
        await asyncio.to_thread(_send_smtp, integration.config, message)
    except (
        smtplib.SMTPRecipientsRefused,
        smtplib.SMTPAuthenticationError,
        smtplib.SMTPSenderRefused,
    ) as exc:
        raise DeliveryError(f"SMTP rejected the message: {exc}", permanent=True) from exc
    except (smtplib.SMTPException, OSError) as exc:
        raise DeliveryError(f"SMTP error: {exc}") from exc
    return {"smtp_host": integration.config.get("host")}


async def deliver_message(integration: Integration, message: OutboundMessage) -> dict[str, Any]:
    """Send ``message`` through ``integration`` and return delivery metadata."""
    kind = IntegrationType(integration.type)
    if kind == IntegrationType.SANDBOX:
        return {
            "adapter": "sandbox",
            "note": "Recorded only; sandbox integrations never deliver externally",
        }
    if kind == IntegrationType.SLACK:
        return {"adapter": "slack"} | await _deliver_slack(integration, message)
    if kind == IntegrationType.EMAIL_SMTP:
        return {"adapter": "smtp"} | await _deliver_email(integration, message)
    if kind in (IntegrationType.OUTBOUND_WEBHOOK, IntegrationType.CRM_WEBHOOK):
        result = await post_signed_json(
            integration, {"event": "message.send", "message": message_payload(message)}
        )
        return {"adapter": "webhook"} | result
    raise DeliveryError(f"Integration type '{kind.value}' cannot deliver messages", permanent=True)
