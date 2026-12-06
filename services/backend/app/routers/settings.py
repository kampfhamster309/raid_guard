"""
Settings API — configurable runtime parameters (RAID-010+).

Endpoints
---------
GET/PUT  /api/settings/push-threshold   Alert severity push threshold
GET/PUT  /api/settings/ha               Home Assistant integration toggle
POST     /api/settings/ha/test          Send a test notification to HA
GET/PUT  /api/settings/gotify           Gotify integration toggle
POST     /api/settings/gotify/test      Send a test notification to Gotify
GET/PUT  /api/settings/llm              LM Studio configuration
POST     /api/settings/llm/test         Send a synthetic alert to the LLM and return the raw response
GET/PUT  /api/settings/edition          Edition feature flag (basic | pro)
"""

import asyncio
import json
import os

import httpx
from fastapi import APIRouter, Depends, HTTPException
from openai import AsyncOpenAI
from pydantic import BaseModel

from ..auth import require_admin, require_auth
from ..backends.gotify import GotifyBackend, get_gotify_config
from ..backends.homeassistant import HomeAssistantBackend
from ..dependencies import get_pool
from .. import geoip
from ..edition import EDITION_PRO, VALID_EDITIONS, get_edition, set_edition
from ..enricher import _ENRICHMENT_RESPONSE_FORMAT, _SYSTEM_PROMPT, _build_user_prompt
from ..llm_config import get_llm_config

router = APIRouter(prefix="/api/settings", tags=["settings"])

# ── Push threshold ────────────────────────────────────────────────────────────

_VALID_THRESHOLDS = {"info", "warning", "critical"}
_THRESHOLD_KEY = "push_threshold"
_THRESHOLD_DEFAULT = "warning"


class ThresholdResponse(BaseModel):
    threshold: str


class ThresholdRequest(BaseModel):
    threshold: str


@router.get("/push-threshold", response_model=ThresholdResponse)
async def get_push_threshold(
    pool=Depends(get_pool),
    _=Depends(require_auth),
):
    """Return the current alert severity push threshold."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT value FROM config WHERE key = $1", _THRESHOLD_KEY
        )
    return ThresholdResponse(threshold=row["value"] if row else _THRESHOLD_DEFAULT)


@router.put("/push-threshold", response_model=ThresholdResponse)
async def set_push_threshold(
    body: ThresholdRequest,
    pool=Depends(get_pool),
    _=Depends(require_admin),
):
    """Persist the alert severity push threshold (info | warning | critical)."""
    if body.threshold not in _VALID_THRESHOLDS:
        raise HTTPException(
            status_code=422,
            detail=f"threshold must be one of: {', '.join(sorted(_VALID_THRESHOLDS))}",
        )
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO config(key, value) VALUES($1, $2) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            _THRESHOLD_KEY,
            body.threshold,
        )
    return ThresholdResponse(threshold=body.threshold)


# ── Edition (basic / pro) ─────────────────────────────────────────────────────


class EditionModel(BaseModel):
    edition: str


@router.get("/edition", response_model=EditionModel)
async def get_edition_setting(
    pool=Depends(get_pool),
    _=Depends(require_auth),
):
    """Return the active edition — gates pro-only features in the UI and API."""
    return EditionModel(edition=await get_edition(pool))


@router.put("/edition", response_model=EditionModel)
async def set_edition_setting(
    body: EditionModel,
    pool=Depends(get_pool),
    _=Depends(require_admin),
):
    """Switch between the basic and pro editions."""
    if body.edition not in VALID_EDITIONS:
        raise HTTPException(
            status_code=422,
            detail=f"edition must be one of: {', '.join(sorted(VALID_EDITIONS))}",
        )
    await set_edition(pool, body.edition)
    if body.edition == EDITION_PRO:
        geoip.request_update()  # fetch GeoIP databases now instead of at the next 6h check
    return EditionModel(edition=body.edition)


# ── Home Assistant ────────────────────────────────────────────────────────────

_HA_ENABLED_KEY = "ha_enabled"
_HA_HEALTH_ALERTS_KEY = "ha_health_alerts_enabled"


class HaSettingsResponse(BaseModel):
    enabled: bool
    configured: bool  # True when HA_WEBHOOK_URL env var is set
    health_alerts_enabled: bool


class HaSettingsRequest(BaseModel):
    enabled: bool | None = None
    health_alerts_enabled: bool | None = None


def _ha_configured() -> bool:
    return bool(os.environ.get("HA_WEBHOOK_URL", "").strip())


def _row_to_bool(row, default: bool = True) -> bool:
    return row["value"].lower() != "false" if row else default


@router.get("/ha", response_model=HaSettingsResponse)
async def get_ha_settings(
    pool=Depends(get_pool),
    _=Depends(require_auth),
):
    """Return current HA integration state."""
    async with pool.acquire() as conn:
        ha_row = await conn.fetchrow(
            "SELECT value FROM config WHERE key = $1", _HA_ENABLED_KEY
        )
        health_row = await conn.fetchrow(
            "SELECT value FROM config WHERE key = $1", _HA_HEALTH_ALERTS_KEY
        )
    return HaSettingsResponse(
        enabled=_row_to_bool(ha_row),
        configured=_ha_configured(),
        health_alerts_enabled=_row_to_bool(health_row),
    )


@router.put("/ha", response_model=HaSettingsResponse)
async def set_ha_settings(
    body: HaSettingsRequest,
    pool=Depends(get_pool),
    _=Depends(require_admin),
):
    """Enable or disable HA push notifications at runtime. Both fields are optional."""
    async with pool.acquire() as conn:
        if body.enabled is not None:
            await conn.execute(
                "INSERT INTO config(key, value) VALUES($1, $2) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                _HA_ENABLED_KEY,
                str(body.enabled).lower(),
            )
        if body.health_alerts_enabled is not None:
            await conn.execute(
                "INSERT INTO config(key, value) VALUES($1, $2) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                _HA_HEALTH_ALERTS_KEY,
                str(body.health_alerts_enabled).lower(),
            )
        ha_row = await conn.fetchrow(
            "SELECT value FROM config WHERE key = $1", _HA_ENABLED_KEY
        )
        health_row = await conn.fetchrow(
            "SELECT value FROM config WHERE key = $1", _HA_HEALTH_ALERTS_KEY
        )
    # Use the sent value when provided so the response reflects the write
    # even if the test/mock doesn't persist it.
    final_enabled = body.enabled if body.enabled is not None else _row_to_bool(ha_row)
    final_health = body.health_alerts_enabled if body.health_alerts_enabled is not None else _row_to_bool(health_row)
    return HaSettingsResponse(
        enabled=final_enabled,
        configured=_ha_configured(),
        health_alerts_enabled=final_health,
    )


@router.post("/ha/test", status_code=200)
async def test_ha_send(
    pool=Depends(get_pool),
    _=Depends(require_admin),
):
    """Send a synthetic test notification to the configured HA webhook."""
    url = os.environ.get("HA_WEBHOOK_URL", "").strip()
    if not url:
        raise HTTPException(status_code=422, detail="HA_WEBHOOK_URL is not configured")
    dashboard_url = os.environ.get("DASHBOARD_URL", "").strip()
    backend = HomeAssistantBackend(url, dashboard_url=dashboard_url)
    try:
        await backend.send_test()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return {"ok": True}


# ── Gotify ────────────────────────────────────────────────────────────────────

_GOTIFY_ENABLED_KEY = "gotify_enabled"
_GOTIFY_HEALTH_ALERTS_KEY = "gotify_health_alerts_enabled"


class GotifySettingsResponse(BaseModel):
    enabled: bool
    configured: bool  # True when a server URL and an alert app token are available (DB or env)
    health_alerts_enabled: bool
    url: str = ""
    # Tokens are secrets: only report whether one is set, never the value.
    app_token_set: bool = False
    health_app_token_set: bool = False  # a separate health token (else the alert token is used)


class GotifySettingsRequest(BaseModel):
    enabled: bool | None = None
    health_alerts_enabled: bool | None = None
    url: str | None = None  # "" clears the stored URL (falls back to GOTIFY_URL)
    app_token: str | None = None  # None or "" keeps the stored token
    health_app_token: str | None = None  # None or "" keeps the stored token


async def _gotify_response(pool, enabled: bool, health_enabled: bool) -> GotifySettingsResponse:
    cfg = await get_gotify_config(pool)
    return GotifySettingsResponse(
        enabled=enabled,
        configured=bool(cfg["url"] and cfg["app_token"]),
        health_alerts_enabled=health_enabled,
        url=cfg["url"],
        app_token_set=bool(cfg["app_token"]),
        health_app_token_set=bool(cfg["health_app_token"]),
    )


@router.get("/gotify", response_model=GotifySettingsResponse)
async def get_gotify_settings(
    pool=Depends(get_pool),
    _=Depends(require_auth),
):
    """Return current Gotify integration state."""
    async with pool.acquire() as conn:
        gotify_row = await conn.fetchrow(
            "SELECT value FROM config WHERE key = $1", _GOTIFY_ENABLED_KEY
        )
        health_row = await conn.fetchrow(
            "SELECT value FROM config WHERE key = $1", _GOTIFY_HEALTH_ALERTS_KEY
        )
    return await _gotify_response(pool, _row_to_bool(gotify_row), _row_to_bool(health_row))


@router.put("/gotify", response_model=GotifySettingsResponse)
async def set_gotify_settings(
    body: GotifySettingsRequest,
    pool=Depends(get_pool),
    _=Depends(require_admin),
):
    """Update Gotify toggles and/or server URL and app tokens. All fields are optional."""
    updates: dict[str, str] = {}
    if body.url is not None:
        url = body.url.strip()
        if url and not url.startswith(("http://", "https://")):
            raise HTTPException(status_code=422, detail="Gotify URL must start with http:// or https://")
        updates["gotify_url"] = url.rstrip("/")
    if body.app_token:
        updates["gotify_app_token"] = body.app_token.strip()
    if body.health_app_token:
        updates["gotify_health_app_token"] = body.health_app_token.strip()

    async with pool.acquire() as conn:
        for key, value in updates.items():
            await conn.execute(
                "INSERT INTO config(key, value) VALUES($1, $2) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                key,
                value,
            )
        if body.enabled is not None:
            await conn.execute(
                "INSERT INTO config(key, value) VALUES($1, $2) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                _GOTIFY_ENABLED_KEY,
                str(body.enabled).lower(),
            )
        if body.health_alerts_enabled is not None:
            await conn.execute(
                "INSERT INTO config(key, value) VALUES($1, $2) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                _GOTIFY_HEALTH_ALERTS_KEY,
                str(body.health_alerts_enabled).lower(),
            )
        gotify_row = await conn.fetchrow(
            "SELECT value FROM config WHERE key = $1", _GOTIFY_ENABLED_KEY
        )
        health_row = await conn.fetchrow(
            "SELECT value FROM config WHERE key = $1", _GOTIFY_HEALTH_ALERTS_KEY
        )
    final_enabled = body.enabled if body.enabled is not None else _row_to_bool(gotify_row)
    final_health = body.health_alerts_enabled if body.health_alerts_enabled is not None else _row_to_bool(health_row)
    return await _gotify_response(pool, final_enabled, final_health)


@router.post("/gotify/test", status_code=200)
async def test_gotify_send(
    pool=Depends(get_pool),
    _=Depends(require_admin),
):
    """Send a synthetic test notification to the configured Gotify server."""
    cfg = await get_gotify_config(pool)
    if not cfg["url"] or not cfg["app_token"]:
        raise HTTPException(status_code=422, detail="Gotify server URL and app token are not configured")
    dashboard_url = os.environ.get("DASHBOARD_URL", "").strip()
    backend = GotifyBackend(cfg["url"], cfg["app_token"], dashboard_url=dashboard_url)
    try:
        await backend.send_test()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return {"ok": True}


# ── LLM configuration ─────────────────────────────────────────────────────────

_LLM_DB_KEYS = {
    "url":         "lm_studio_url",
    "model":       "lm_studio_model",
    "timeout":     "lm_enrichment_timeout",
    "max_tokens":  "lm_max_tokens",
    "temperature": "lm_temperature",
}

_SYNTHETIC_ALERT = {
    "id": "00000000-0000-0000-0000-000000000000",
    "timestamp": "2026-01-01T00:00:00Z",
    "src_ip": "192.168.1.100",
    "dst_ip": "8.8.8.8",
    "dst_port": 53,
    "proto": "UDP",
    "signature": "ET INFO DNS Query to a Suspicious Domain",
    "category": "Potentially Bad Traffic",
    "severity": "info",
}


class LlmSettingsResponse(BaseModel):
    url: str
    model: str
    timeout: int
    max_tokens: int
    temperature: float


class LlmSettingsRequest(BaseModel):
    url: str
    model: str
    timeout: int
    max_tokens: int
    temperature: float = 0.0


@router.get("/llm", response_model=LlmSettingsResponse)
async def get_llm_settings(
    pool=Depends(get_pool),
    _=Depends(require_auth),
):
    """Return the current LLM configuration (DB values override env vars)."""
    cfg = await get_llm_config(pool)
    return LlmSettingsResponse(
        url=cfg["url"],
        model=cfg["model"],
        timeout=int(cfg["timeout"]),
        max_tokens=int(cfg["max_tokens"]),
        temperature=float(cfg["temperature"]),
    )


@router.put("/llm", response_model=LlmSettingsResponse)
async def set_llm_settings(
    body: LlmSettingsRequest,
    pool=Depends(get_pool),
    _=Depends(require_admin),
):
    """Persist LLM configuration to the config table."""
    if not 1 <= body.timeout <= 600:
        raise HTTPException(status_code=422, detail="timeout must be between 1 and 600 seconds")
    if not 64 <= body.max_tokens <= 16384:
        raise HTTPException(status_code=422, detail="max_tokens must be between 64 and 16384")
    if not 0.0 <= body.temperature <= 2.0:
        raise HTTPException(status_code=422, detail="temperature must be between 0.0 and 2.0")

    updates = {
        _LLM_DB_KEYS["url"]:         body.url.strip(),
        _LLM_DB_KEYS["model"]:       body.model.strip(),
        _LLM_DB_KEYS["timeout"]:     str(body.timeout),
        _LLM_DB_KEYS["max_tokens"]:  str(body.max_tokens),
        _LLM_DB_KEYS["temperature"]: str(body.temperature),
    }
    async with pool.acquire() as conn:
        for key, value in updates.items():
            await conn.execute(
                "INSERT INTO config(key, value) VALUES($1, $2) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                key, value,
            )
    return LlmSettingsResponse(
        url=body.url.strip(),
        model=body.model.strip(),
        timeout=body.timeout,
        max_tokens=body.max_tokens,
        temperature=body.temperature,
    )


class LlmStatusResponse(BaseModel):
    available: bool
    model: str | None = None


@router.get("/llm/status", response_model=LlmStatusResponse)
async def get_llm_status(
    pool=Depends(get_pool),
    _=Depends(require_auth),
):
    """Ping the LM Studio server and return availability + the first loaded model name."""
    cfg = await get_llm_config(pool)
    url = cfg.get("url", "").strip()
    if not url:
        return LlmStatusResponse(available=False)
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(f"{url}/models")
        if resp.status_code == 200:
            data = resp.json().get("data", [])
            model: str | None = data[0]["id"] if data else None
            return LlmStatusResponse(available=True, model=model)
    except Exception:
        pass
    return LlmStatusResponse(available=False)


class LlmTestResponse(BaseModel):
    content: str


@router.post("/llm/test", response_model=LlmTestResponse)
async def test_llm(
    pool=Depends(get_pool),
    _=Depends(require_admin),
):
    """Send a synthetic alert to the LLM and return the raw response content.

    Uses the currently saved DB configuration.  Save your settings before
    running a test to ensure the latest values are used.
    """
    cfg = await get_llm_config(pool)
    if not cfg["url"] or not cfg["model"]:
        raise HTTPException(
            status_code=422,
            detail="LM Studio URL and model must be configured before running a test.",
        )

    client = AsyncOpenAI(base_url=cfg["url"], api_key="lm-studio")
    timeout = float(cfg["timeout"])
    max_tokens = int(cfg["max_tokens"])
    temperature = float(cfg["temperature"])

    try:
        response = await asyncio.wait_for(
            client.chat.completions.create(
                model=cfg["model"],
                messages=[
                    {"role": "system", "content": _SYSTEM_PROMPT},
                    {"role": "user", "content": _build_user_prompt(_SYNTHETIC_ALERT)},
                ],
                response_format=_ENRICHMENT_RESPONSE_FORMAT,
                temperature=temperature,
                max_tokens=max_tokens,
            ),
            timeout=timeout,
        )
        content = response.choices[0].message.content or ""
    except asyncio.TimeoutError:
        raise HTTPException(
            status_code=504,
            detail=f"LLM request timed out after {int(timeout)}s.",
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    finally:
        await client.close()

    return LlmTestResponse(content=content)
