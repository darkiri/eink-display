"""Optional non-blocking forwarding of ESP32 telemetry to a Home Assistant webhook."""

from __future__ import annotations

import logging
from datetime import datetime

import httpx

from app.models import DeviceTelemetry

logger = logging.getLogger("eink_server.telemetry")


async def forward_telemetry_to_ha(
    *,
    ha_base_url: str,
    webhook_id: str,
    telemetry: DeviceTelemetry,
    received_at: datetime,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout_seconds: float = 5.0,
) -> bool:
    """POST validated ESP32 telemetry to Home Assistant's webhook endpoint."""
    url = f"{ha_base_url.rstrip('/')}/api/webhook/{webhook_id}"
    payload = {
        "battery_v": telemetry.battery_v,
        "battery_pct": telemetry.battery_pct,
        "rssi_dbm": telemetry.rssi_dbm,
        "wake_reason": telemetry.wake_reason,
        "received_at": received_at.isoformat(),
    }
    try:
        async with httpx.AsyncClient(timeout=timeout_seconds, transport=transport) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
        return True
    except httpx.HTTPError as exc:
        logger.warning("Failed to forward ESP32 telemetry to HA webhook: %s", type(exc).__name__)
        return False
