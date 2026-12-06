"""
Gotify notification backend.

Sends push notifications to a self-hosted Gotify server (https://gotify.net)
for qualifying alerts and for pipeline health transitions. Server URL and
application tokens (created in the Gotify web UI) are set in Config →
Notifications and stored in the ``config`` table; ``GOTIFY_URL`` /
``GOTIFY_APP_TOKEN`` / ``GOTIFY_HEALTH_APP_TOKEN`` are the fallback. They are
read on every send, so changes apply without a restart.

Unlike the Home Assistant backend (a single "message" string plugged into an
HA automation), Gotify renders Markdown natively, so messages here carry the
full alert context — signature, source/destination, category, timestamp, and
(when available) the AI summary, severity reasoning, and recommended action
— not just a one-line summary.

Payload fields
--------------
title      "raid_guard — <SEVERITY>"
message    Markdown: signature + connection details, plus AI enrichment
           (summary / severity reasoning / recommended action) when present
priority   Gotify priority (0-10); mapped from severity so low-signal `info`
           alerts stay quiet while `critical` ones use Gotify's top tier —
           high enough to trigger a heads-up notification / bypass DND on
           clients that respect priority (Gotify's Android app does, at 8+)
extras     Markdown rendering hint, plus a deep link to the dashboard (if
           DASHBOARD_URL is set) rendered as a clickable notification by
           Gotify clients that support it.
"""

import logging
import os
from datetime import datetime, timezone

import httpx

from ..config_flag import config_flag

logger = logging.getLogger(__name__)

_TIMEOUT = httpx.Timeout(10.0)
_GOTIFY_ENABLED_KEY = "gotify_enabled"
_GOTIFY_HEALTH_ALERTS_KEY = "gotify_health_alerts_enabled"

# 0-3 = min/low (quiet, no heads-up), 4-7 = normal, 8-10 = high (heads-up,
# bypasses do-not-disturb on clients that honour priority).
_PRIORITY_BY_SEVERITY = {"info": 2, "warning": 5, "critical": 10}
_PRIORITY_HEALTH_RECOVERED = 5
_PRIORITY_HEALTH_UNHEALTHY = 10

# config table key → (result field, env-var fallback)
_CONFIG_KEYS = {
    "gotify_url": ("url", "GOTIFY_URL"),
    "gotify_app_token": ("app_token", "GOTIFY_APP_TOKEN"),
    "gotify_health_app_token": ("health_app_token", "GOTIFY_HEALTH_APP_TOKEN"),
}


async def get_gotify_config(pool) -> dict:
    """Return ``{url, app_token, health_app_token}``: DB value, else env var, else ""."""
    result = {field: "" for field, _ in _CONFIG_KEYS.values()}
    if pool is not None:
        try:
            async with pool.acquire() as conn:
                rows = await conn.fetch(
                    "SELECT key, value FROM config WHERE key = ANY($1::text[])",
                    list(_CONFIG_KEYS),
                )
            for row in rows:
                result[_CONFIG_KEYS[row["key"]][0]] = (row["value"] or "").strip()
        except Exception as exc:
            logger.debug("Gotify config DB read failed, using env vars: %s", exc)
    for field, env in _CONFIG_KEYS.values():
        if not result[field]:
            result[field] = os.environ.get(env, "").strip()
    return result


class GotifyBackend:
    name = "gotify"

    def __init__(
        self,
        base_url: str = "",
        app_token: str = "",
        pool=None,
        dashboard_url: str = "",
        health_app_token: str = "",
    ) -> None:
        self._url = base_url.rstrip("/")
        self._token = app_token
        self._pool = pool
        self._dashboard_url = dashboard_url.rstrip("/")
        self._health_token = health_app_token or app_token

    @classmethod
    def from_env(cls, pool=None) -> "GotifyBackend":
        """Always return an instance: URL/tokens are resolved from DB/env per send,
        so Gotify can be configured later from the dashboard without a restart."""
        dashboard_url = os.environ.get("DASHBOARD_URL", "").strip()
        return cls(pool=pool, dashboard_url=dashboard_url)

    async def _resolve(self) -> tuple[str, str, str]:
        """Return ``(url, alert_token, health_token)``; explicit constructor args win."""
        if self._url:
            return self._url, self._token, self._health_token
        cfg = await get_gotify_config(self._pool)
        return (
            cfg["url"].rstrip("/"),
            cfg["app_token"],
            cfg["health_app_token"] or cfg["app_token"],
        )

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _build_message(self, alert: dict) -> str:
        """Build the Markdown message body — full alert context, not just a one-liner."""
        signature = alert.get("signature") or "Unknown alert"
        src_ip = alert.get("src_ip") or "unknown"
        dst_ip = alert.get("dst_ip")
        dst_port = alert.get("dst_port")
        proto = alert.get("proto")
        category = alert.get("category")
        timestamp = alert.get("timestamp")

        lines = [f"**{signature}**", ""]

        connection = f"Source: `{src_ip}`"
        if dst_ip:
            connection += f" → `{dst_ip}{f':{dst_port}' if dst_port else ''}`"
            if proto:
                connection += f" ({proto})"
        lines.append(connection)

        if category:
            lines.append(f"Category: {category}")
        if timestamp:
            lines.append(f"Time: {timestamp}")

        enrichment = alert.get("enrichment_json")
        if isinstance(enrichment, dict):
            summary = enrichment.get("summary")
            severity_reasoning = enrichment.get("severity_reasoning")
            recommended_action = enrichment.get("recommended_action")
            if summary:
                lines += ["", summary]
            if severity_reasoning:
                lines += ["", f"_Why this severity:_ {severity_reasoning}"]
            if recommended_action:
                lines.append(f"_Recommended action:_ {recommended_action}")

        return "\n".join(lines)

    def _build_payload(self, alert: dict) -> dict:
        """Build the JSON payload sent to the Gotify message endpoint."""
        alert_id = str(alert.get("id", ""))
        severity = alert.get("severity", "info")

        payload = {
            "title": f"raid_guard — {severity.upper()}",
            "message": self._build_message(alert),
            "priority": _PRIORITY_BY_SEVERITY.get(severity, 2),
            "extras": {"client::display": {"contentType": "text/markdown"}},
        }

        if self._dashboard_url and alert_id:
            payload["extras"]["client::notification"] = {
                "click": {"url": f"{self._dashboard_url}?alert={alert_id}"}
            }
        return payload

    def _build_health_payload(self, component: str, component_label: str, ok: bool) -> dict:
        return {
            "title": f"raid_guard — {'Component Recovered' if ok else 'Component Unhealthy'}",
            "message": f"**{component_label}** {'has recovered.' if ok else 'is unhealthy.'}",
            "priority": _PRIORITY_HEALTH_RECOVERED if ok else _PRIORITY_HEALTH_UNHEALTHY,
            "extras": {"client::display": {"contentType": "text/markdown"}},
        }

    async def _post(self, url: str, token: str, payload: dict) -> None:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            # Header, not ?token=: a query param would leak into error messages and logs.
            resp = await client.post(f"{url}/message", headers={"X-Gotify-Key": token}, json=payload)
            resp.raise_for_status()
        logger.debug("Gotify POST %s/message → HTTP %s", url, resp.status_code)

    # ── Public interface ──────────────────────────────────────────────────────

    async def send(self, alert: dict) -> None:
        """Dispatch one alert. Silently skips if no alert token or Gotify is disabled."""
        url, token, _ = await self._resolve()
        if not url or not token:
            logger.debug("Gotify not configured; skipping alert %s", alert.get("id"))
            return
        if not await config_flag(self._pool, _GOTIFY_ENABLED_KEY):
            logger.debug("Gotify notifications disabled; skipping alert %s", alert.get("id"))
            return
        await self._post(url, token, self._build_payload(alert))
        logger.debug("Gotify delivered alert %s", alert.get("id"))

    async def send_test(self) -> None:
        """Send a synthetic test notification, bypassing the enabled flag.

        Raises ``ValueError`` if no server URL / alert token is configured."""
        url, token, _ = await self._resolve()
        if not url or not token:
            raise ValueError("Gotify server URL and app token are not configured")
        test_alert = {
            "id": "00000000-0000-0000-0000-000000000000",
            "severity": "info",
            "signature": "raid_guard test notification",
            "category": "Test",
            "src_ip": "127.0.0.1",
            "dst_ip": "127.0.0.1",
            "dst_port": 0,
            "proto": "TCP",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "enrichment_json": {
                "summary": "This is a synthetic test alert — no action needed.",
                "severity_reasoning": "Test notifications are always sent at info severity.",
                "recommended_action": "None — this confirms your Gotify connection works.",
            },
        }
        await self._post(url, token, self._build_payload(test_alert))
        logger.info("Gotify test notification sent successfully")

    async def send_health_alert(self, component: str, component_label: str, ok: bool) -> None:
        """Dispatch one health transition. Swallows errors — health pings must not crash the watcher."""
        try:
            url, _, health_token = await self._resolve()
            if not url or not health_token:
                return
            if not await config_flag(self._pool, _GOTIFY_HEALTH_ALERTS_KEY):
                logger.debug("Gotify health alerts disabled; skipping %s", component)
                return
            await self._post(url, health_token, self._build_health_payload(component, component_label, ok))
            logger.info("Gotify health notification sent: %s ok=%s", component, ok)
        except Exception as exc:
            logger.warning("Gotify health notification failed for %s: %s", component, exc)
