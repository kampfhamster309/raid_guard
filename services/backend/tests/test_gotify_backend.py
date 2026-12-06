"""
Unit tests for backends/gotify.py and the Gotify-related settings endpoints.
No real HTTP calls or DB connections are made.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient, ASGITransport

from app.backends.gotify import GotifyBackend, get_gotify_config
from app.main import app


# ── Fixtures ──────────────────────────────────────────────────────────────────


def _make_pool(fetchrow_return=None):
    conn = AsyncMock()
    conn.fetchrow = AsyncMock(return_value=fetchrow_return)
    conn.execute = AsyncMock()
    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=False)
    return pool, conn


def _mock_post_ok():
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.raise_for_status = MagicMock()
    mock_client = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    mock_client.post = AsyncMock(return_value=mock_response)
    return mock_client


# ── from_env ──────────────────────────────────────────────────────────────────


def _clear_gotify_env(monkeypatch):
    for var in ("GOTIFY_URL", "GOTIFY_APP_TOKEN", "GOTIFY_HEALTH_APP_TOKEN"):
        monkeypatch.delenv(var, raising=False)


def test_from_env_always_returns_backend_even_when_unconfigured(monkeypatch):
    """Gotify can be configured from the dashboard later, so the backend must
    exist in the notification router even with no env vars set."""
    _clear_gotify_env(monkeypatch)
    backend = GotifyBackend.from_env()
    assert backend is not None
    assert backend.name == "gotify"


def test_from_env_reads_dashboard_url(monkeypatch):
    monkeypatch.setenv("DASHBOARD_URL", "http://192.168.1.5:3000")
    backend = GotifyBackend.from_env()
    assert backend._dashboard_url == "http://192.168.1.5:3000"


# ── get_gotify_config / runtime resolution ───────────────────────────────────


def _make_config_pool(rows: dict[str, str], flag_value=None):
    """Pool whose config table holds *rows*; flag lookups return *flag_value*."""
    conn = AsyncMock()
    conn.fetch = AsyncMock(return_value=[{"key": k, "value": v} for k, v in rows.items()])
    conn.fetchrow = AsyncMock(return_value=None if flag_value is None else {"value": flag_value})
    conn.execute = AsyncMock()
    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=False)
    return pool, conn


@pytest.mark.asyncio
async def test_config_db_values_win_over_env(monkeypatch):
    monkeypatch.setenv("GOTIFY_URL", "http://env.local")
    monkeypatch.setenv("GOTIFY_APP_TOKEN", "envtok")
    pool, _ = _make_config_pool({"gotify_url": "http://db.local", "gotify_app_token": "dbtok"})
    cfg = await get_gotify_config(pool)
    assert cfg == {"url": "http://db.local", "app_token": "dbtok", "health_app_token": ""}


@pytest.mark.asyncio
async def test_config_falls_back_to_env_per_field(monkeypatch):
    monkeypatch.setenv("GOTIFY_URL", "http://env.local")
    monkeypatch.setenv("GOTIFY_APP_TOKEN", "envtok")
    pool, _ = _make_config_pool({"gotify_url": "", "gotify_health_app_token": "dbhealth"})
    cfg = await get_gotify_config(pool)
    assert cfg == {"url": "http://env.local", "app_token": "envtok", "health_app_token": "dbhealth"}


@pytest.mark.asyncio
async def test_config_falls_back_to_env_when_db_down(monkeypatch):
    monkeypatch.setenv("GOTIFY_URL", "http://env.local")
    monkeypatch.setenv("GOTIFY_APP_TOKEN", "envtok")
    pool = MagicMock()
    pool.acquire.side_effect = Exception("db down")
    cfg = await get_gotify_config(pool)
    assert cfg["url"] == "http://env.local" and cfg["app_token"] == "envtok"


@pytest.mark.asyncio
async def test_send_uses_db_config_without_restart(monkeypatch):
    """A token changed in the dashboard is used on the very next alert."""
    _clear_gotify_env(monkeypatch)
    pool, _ = _make_config_pool({"gotify_url": "http://new-gotify.local/", "gotify_app_token": "newtok"})
    backend = GotifyBackend.from_env(pool)
    mock_client = _mock_post_ok()
    with patch("app.backends.gotify.httpx.AsyncClient", return_value=mock_client):
        await backend.send({"id": "1", "severity": "critical", "signature": "x"})
    args, kwargs = mock_client.post.call_args
    assert args[0] == "http://new-gotify.local/message"
    assert kwargs["headers"] == {"X-Gotify-Key": "newtok"}


@pytest.mark.asyncio
async def test_send_skips_when_unconfigured(monkeypatch):
    _clear_gotify_env(monkeypatch)
    pool, _ = _make_config_pool({})
    backend = GotifyBackend.from_env(pool)
    with patch("app.backends.gotify.httpx.AsyncClient") as client_cls:
        await backend.send({"id": "1", "severity": "critical"})
    client_cls.assert_not_called()


@pytest.mark.asyncio
async def test_health_alert_uses_separate_health_token_from_db(monkeypatch):
    _clear_gotify_env(monkeypatch)
    pool, _ = _make_config_pool({
        "gotify_url": "http://g.local",
        "gotify_app_token": "alerttok",
        "gotify_health_app_token": "healthtok",
    })
    backend = GotifyBackend.from_env(pool)
    mock_client = _mock_post_ok()
    with patch("app.backends.gotify.httpx.AsyncClient", return_value=mock_client):
        await backend.send_health_alert("db", "TimescaleDB", ok=False)
    assert mock_client.post.call_args.kwargs["headers"] == {"X-Gotify-Key": "healthtok"}


@pytest.mark.asyncio
async def test_health_alert_falls_back_to_alert_token(monkeypatch):
    _clear_gotify_env(monkeypatch)
    pool, _ = _make_config_pool({"gotify_url": "http://g.local", "gotify_app_token": "alerttok"})
    backend = GotifyBackend.from_env(pool)
    mock_client = _mock_post_ok()
    with patch("app.backends.gotify.httpx.AsyncClient", return_value=mock_client):
        await backend.send_health_alert("db", "TimescaleDB", ok=True)
    assert mock_client.post.call_args.kwargs["headers"] == {"X-Gotify-Key": "alerttok"}


# ── _build_payload ────────────────────────────────────────────────────────────


def test_build_payload_signature_only_when_no_enrichment_or_connection_info():
    backend = GotifyBackend("http://gotify.local", "tok")
    payload = backend._build_payload({
        "id": "abc-123",
        "severity": "critical",
        "signature": "ET MALWARE Beacon",
        "src_ip": "192.168.1.5",
    })
    assert "**ET MALWARE Beacon**" in payload["message"]
    assert "Source: `192.168.1.5`" in payload["message"]
    assert payload["title"] == "raid_guard — CRITICAL"
    assert payload["priority"] == 10


def test_build_payload_includes_full_connection_details():
    backend = GotifyBackend("http://gotify.local", "tok")
    payload = backend._build_payload({
        "id": "abc-123",
        "severity": "warning",
        "signature": "ET SCAN",
        "category": "Attempted Information Leak",
        "src_ip": "10.0.0.1",
        "dst_ip": "8.8.8.8",
        "dst_port": 443,
        "proto": "TCP",
        "timestamp": "2026-04-11T14:32:00+00:00",
    })
    assert "Source: `10.0.0.1` → `8.8.8.8:443` (TCP)" in payload["message"]
    assert "Category: Attempted Information Leak" in payload["message"]
    assert "Time: 2026-04-11T14:32:00+00:00" in payload["message"]
    assert payload["priority"] == 5


def test_build_payload_includes_ai_enrichment_when_available():
    backend = GotifyBackend("http://gotify.local", "tok")
    payload = backend._build_payload({
        "id": "abc-123",
        "severity": "warning",
        "signature": "ET SCAN",
        "src_ip": "10.0.0.1",
        "enrichment_json": {
            "summary": "Port scan detected on subnet",
            "severity_reasoning": "Multiple ports probed in a short window.",
            "recommended_action": "Block the source IP if scanning continues.",
        },
    })
    assert "Port scan detected on subnet" in payload["message"]
    assert "_Why this severity:_ Multiple ports probed in a short window." in payload["message"]
    assert "_Recommended action:_ Block the source IP if scanning continues." in payload["message"]


def test_build_payload_ignores_legacy_enrichment_key():
    """Regression guard: the enricher publishes 'enrichment_json', not 'enrichment'."""
    backend = GotifyBackend("http://gotify.local", "tok")
    payload = backend._build_payload({
        "id": "abc-123",
        "severity": "info",
        "signature": "ET SCAN",
        "src_ip": "10.0.0.1",
        "enrichment": {"summary": "Should not appear"},
    })
    assert "Should not appear" not in payload["message"]


def test_build_payload_defaults_priority_for_info():
    backend = GotifyBackend("http://gotify.local", "tok")
    payload = backend._build_payload({"id": "x", "severity": "info"})
    assert payload["priority"] == 2


def test_build_payload_always_sets_markdown_content_type():
    backend = GotifyBackend("http://gotify.local", "tok", dashboard_url="")
    payload = backend._build_payload({"id": "uuid-001", "severity": "info"})
    assert payload["extras"]["client::display"]["contentType"] == "text/markdown"
    assert "client::notification" not in payload["extras"]


def test_build_payload_includes_click_extra_when_dashboard_url_set():
    backend = GotifyBackend("http://gotify.local", "tok", dashboard_url="http://192.168.1.5:3000")
    payload = backend._build_payload({"id": "uuid-001", "severity": "info"})
    assert payload["extras"]["client::notification"]["click"]["url"] == "http://192.168.1.5:3000?alert=uuid-001"
    assert payload["extras"]["client::display"]["contentType"] == "text/markdown"


# ── send ──────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_send_posts_when_enabled():
    pool, _ = _make_pool(fetchrow_return=None)  # no row → enabled
    backend = GotifyBackend("http://gotify.local", "tok", pool=pool)
    mock_client = _mock_post_ok()
    with patch("app.backends.gotify.httpx.AsyncClient", return_value=mock_client):
        await backend.send({"id": "x", "severity": "warning", "src_ip": "1.2.3.4"})
    mock_client.post.assert_awaited_once()
    call = mock_client.post.call_args
    assert call.args[0] == "http://gotify.local/message"
    assert call.kwargs["headers"] == {"X-Gotify-Key": "tok"}


@pytest.mark.asyncio
async def test_send_skips_when_disabled():
    pool, _ = _make_pool(fetchrow_return={"value": "false"})
    backend = GotifyBackend("http://gotify.local", "tok", pool=pool)
    mock_client = _mock_post_ok()
    with patch("app.backends.gotify.httpx.AsyncClient", return_value=mock_client):
        await backend.send({"id": "x", "severity": "critical"})
    mock_client.post.assert_not_awaited()


@pytest.mark.asyncio
async def test_send_skips_when_no_token():
    backend = GotifyBackend("http://gotify.local", "")
    mock_client = _mock_post_ok()
    with patch("app.backends.gotify.httpx.AsyncClient", return_value=mock_client):
        await backend.send({"id": "x", "severity": "critical"})
    mock_client.post.assert_not_awaited()


@pytest.mark.asyncio
async def test_send_raises_on_http_error():
    pool, _ = _make_pool(fetchrow_return=None)
    backend = GotifyBackend("http://gotify.local", "tok", pool=pool)
    mock_response = MagicMock()
    mock_response.raise_for_status = MagicMock(side_effect=Exception("HTTP 500"))
    mock_client = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    mock_client.post = AsyncMock(return_value=mock_response)
    with patch("app.backends.gotify.httpx.AsyncClient", return_value=mock_client):
        with pytest.raises(Exception, match="HTTP 500"):
            await backend.send({"id": "x", "severity": "critical"})


# ── send_test ─────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_send_test_always_posts():
    """send_test() bypasses the enabled flag and always sends."""
    pool, _ = _make_pool(fetchrow_return={"value": "false"})  # gotify is disabled
    backend = GotifyBackend("http://gotify.local", "tok", pool=pool)
    mock_client = _mock_post_ok()
    with patch("app.backends.gotify.httpx.AsyncClient", return_value=mock_client):
        await backend.send_test()
    mock_client.post.assert_awaited_once()


# ── send_health_alert ────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_send_health_alert_posts_with_health_token():
    pool, _ = _make_pool(fetchrow_return=None)
    backend = GotifyBackend("http://gotify.local", "tok", pool=pool, health_app_token="healthtok")
    mock_client = _mock_post_ok()
    with patch("app.backends.gotify.httpx.AsyncClient", return_value=mock_client):
        await backend.send_health_alert("db", "TimescaleDB", False)
    call = mock_client.post.call_args
    assert call.kwargs["headers"] == {"X-Gotify-Key": "healthtok"}
    payload = call.kwargs["json"]
    assert payload["priority"] == 10
    assert "TimescaleDB" in payload["message"]


@pytest.mark.asyncio
async def test_send_health_alert_falls_back_to_main_token():
    backend = GotifyBackend("http://gotify.local", "tok")
    mock_client = _mock_post_ok()
    with patch("app.backends.gotify.httpx.AsyncClient", return_value=mock_client):
        await backend.send_health_alert("redis", "Redis", True)
    call = mock_client.post.call_args
    assert call.kwargs["headers"] == {"X-Gotify-Key": "tok"}
    assert call.kwargs["json"]["priority"] == 5


@pytest.mark.asyncio
async def test_send_health_alert_skips_when_no_token():
    backend = GotifyBackend("http://gotify.local", "")
    mock_client = _mock_post_ok()
    with patch("app.backends.gotify.httpx.AsyncClient", return_value=mock_client):
        await backend.send_health_alert("db", "TimescaleDB", False)
    mock_client.post.assert_not_awaited()


@pytest.mark.asyncio
async def test_send_health_alert_skips_when_disabled():
    pool, _ = _make_pool(fetchrow_return={"value": "false"})
    backend = GotifyBackend("http://gotify.local", "tok", pool=pool)
    mock_client = _mock_post_ok()
    with patch("app.backends.gotify.httpx.AsyncClient", return_value=mock_client):
        await backend.send_health_alert("db", "TimescaleDB", False)
    mock_client.post.assert_not_awaited()


@pytest.mark.asyncio
async def test_send_health_alert_swallows_http_error():
    pool, _ = _make_pool(fetchrow_return=None)
    backend = GotifyBackend("http://gotify.local", "tok", pool=pool)
    mock_client = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    mock_client.post = AsyncMock(side_effect=Exception("Connection refused"))
    with patch("app.backends.gotify.httpx.AsyncClient", return_value=mock_client):
        await backend.send_health_alert("db", "TimescaleDB", False)  # no exception raised


# ── GET /api/settings/gotify ──────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_get_gotify_settings_default_enabled(monkeypatch):
    monkeypatch.setenv("GOTIFY_URL", "http://gotify.local")
    monkeypatch.setenv("GOTIFY_APP_TOKEN", "tok")
    pool, _ = _make_pool(fetchrow_return=None)
    from app.dependencies import get_pool
    from app.auth import require_admin, require_auth
    app.dependency_overrides[get_pool] = lambda: pool
    app.dependency_overrides[require_auth] = lambda: "admin"
    app.dependency_overrides[require_admin] = lambda: "admin"

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/settings/gotify")

    app.dependency_overrides = {}
    assert resp.status_code == 200
    data = resp.json()
    assert data["enabled"] is True
    assert data["configured"] is True
    assert data["health_alerts_enabled"] is True


@pytest.mark.asyncio
async def test_get_gotify_settings_not_configured(monkeypatch):
    monkeypatch.delenv("GOTIFY_URL", raising=False)
    monkeypatch.delenv("GOTIFY_APP_TOKEN", raising=False)
    pool, _ = _make_pool(fetchrow_return=None)
    from app.dependencies import get_pool
    from app.auth import require_admin, require_auth
    app.dependency_overrides[get_pool] = lambda: pool
    app.dependency_overrides[require_auth] = lambda: "admin"
    app.dependency_overrides[require_admin] = lambda: "admin"

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/settings/gotify")

    app.dependency_overrides = {}
    assert resp.json()["configured"] is False


# ── PUT /api/settings/gotify ───────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_put_gotify_settings_persists_disabled(monkeypatch):
    monkeypatch.setenv("GOTIFY_URL", "http://gotify.local")
    monkeypatch.setenv("GOTIFY_APP_TOKEN", "tok")
    pool, conn = _make_pool()
    from app.dependencies import get_pool
    from app.auth import require_admin, require_auth
    app.dependency_overrides[get_pool] = lambda: pool
    app.dependency_overrides[require_auth] = lambda: "admin"
    app.dependency_overrides[require_admin] = lambda: "admin"

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.put("/api/settings/gotify", json={"enabled": False})

    app.dependency_overrides = {}
    assert resp.status_code == 200
    assert resp.json()["enabled"] is False
    conn.execute.assert_awaited_once()
    _, key, value = conn.execute.call_args[0]
    assert key == "gotify_enabled"
    assert value == "false"


@pytest.mark.asyncio
async def test_put_gotify_settings_persists_health_alerts_disabled(monkeypatch):
    monkeypatch.setenv("GOTIFY_URL", "http://gotify.local")
    monkeypatch.setenv("GOTIFY_APP_TOKEN", "tok")
    pool, conn = _make_pool()
    from app.dependencies import get_pool
    from app.auth import require_admin, require_auth
    app.dependency_overrides[get_pool] = lambda: pool
    app.dependency_overrides[require_auth] = lambda: "admin"
    app.dependency_overrides[require_admin] = lambda: "admin"

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.put("/api/settings/gotify", json={"health_alerts_enabled": False})

    app.dependency_overrides = {}
    assert resp.status_code == 200
    assert resp.json()["health_alerts_enabled"] is False
    conn.execute.assert_awaited_once()
    _, key, value = conn.execute.call_args[0]
    assert key == "gotify_health_alerts_enabled"
    assert value == "false"


# ── POST /api/settings/gotify/test ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_gotify_test_sends_notification(monkeypatch):
    monkeypatch.setenv("GOTIFY_URL", "http://gotify.local")
    monkeypatch.setenv("GOTIFY_APP_TOKEN", "tok")
    monkeypatch.delenv("DASHBOARD_URL", raising=False)
    pool, _ = _make_pool()
    from app.dependencies import get_pool
    from app.auth import require_admin, require_auth
    app.dependency_overrides[get_pool] = lambda: pool
    app.dependency_overrides[require_auth] = lambda: "admin"
    app.dependency_overrides[require_admin] = lambda: "admin"

    mock_client = _mock_post_ok()
    with patch("app.backends.gotify.httpx.AsyncClient", return_value=mock_client):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post("/api/settings/gotify/test")

    app.dependency_overrides = {}
    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    mock_client.post.assert_awaited_once()


@pytest.mark.asyncio
async def test_gotify_test_returns_422_when_not_configured(monkeypatch):
    monkeypatch.delenv("GOTIFY_URL", raising=False)
    monkeypatch.delenv("GOTIFY_APP_TOKEN", raising=False)
    pool, _ = _make_pool()
    from app.dependencies import get_pool
    from app.auth import require_admin, require_auth
    app.dependency_overrides[get_pool] = lambda: pool
    app.dependency_overrides[require_auth] = lambda: "admin"
    app.dependency_overrides[require_admin] = lambda: "admin"

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post("/api/settings/gotify/test")

    app.dependency_overrides = {}
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_gotify_test_returns_502_on_delivery_failure(monkeypatch):
    monkeypatch.setenv("GOTIFY_URL", "http://gotify.local")
    monkeypatch.setenv("GOTIFY_APP_TOKEN", "tok")
    pool, _ = _make_pool()
    from app.dependencies import get_pool
    from app.auth import require_admin, require_auth
    app.dependency_overrides[get_pool] = lambda: pool
    app.dependency_overrides[require_auth] = lambda: "admin"
    app.dependency_overrides[require_admin] = lambda: "admin"

    mock_client = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    mock_client.post = AsyncMock(side_effect=Exception("Connection refused"))
    with patch("app.backends.gotify.httpx.AsyncClient", return_value=mock_client):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post("/api/settings/gotify/test")

    app.dependency_overrides = {}
    assert resp.status_code == 502
    assert "Connection refused" in resp.json()["detail"]


# ── Configuring server URL / tokens via the dashboard ────────────────────────


def _override(pool):
    from app.auth import require_admin, require_auth
    from app.dependencies import get_pool
    app.dependency_overrides[get_pool] = lambda: pool
    app.dependency_overrides[require_auth] = lambda: "admin"
    app.dependency_overrides[require_admin] = lambda: "admin"


def _stored(conn) -> dict:
    """key → value of every config upsert the endpoint executed."""
    return {c.args[1]: c.args[2] for c in conn.execute.call_args_list}


@pytest.mark.asyncio
async def test_put_gotify_stores_url_and_tokens(monkeypatch):
    _clear_gotify_env(monkeypatch)
    pool, conn = _make_config_pool({})
    _override(pool)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.put("/api/settings/gotify", json={
            "url": " http://192.168.178.97:8070/ ",
            "app_token": "Anewtoken",
            "health_app_token": "Hnewtoken",
        })
    app.dependency_overrides = {}
    assert resp.status_code == 200
    stored = _stored(conn)
    assert stored["gotify_url"] == "http://192.168.178.97:8070"
    assert stored["gotify_app_token"] == "Anewtoken"
    assert stored["gotify_health_app_token"] == "Hnewtoken"


@pytest.mark.asyncio
async def test_put_gotify_empty_token_keeps_existing(monkeypatch):
    _clear_gotify_env(monkeypatch)
    pool, conn = _make_config_pool({"gotify_url": "http://g.local", "gotify_app_token": "keepme"})
    _override(pool)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.put("/api/settings/gotify", json={"url": "http://g.local", "app_token": ""})
    app.dependency_overrides = {}
    assert "gotify_app_token" not in _stored(conn)
    assert resp.json()["app_token_set"] is True


@pytest.mark.asyncio
async def test_put_gotify_rejects_url_without_scheme(monkeypatch):
    pool, conn = _make_config_pool({})
    _override(pool)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.put("/api/settings/gotify", json={"url": "192.168.178.97:8070"})
    app.dependency_overrides = {}
    assert resp.status_code == 422
    conn.execute.assert_not_called()


@pytest.mark.asyncio
async def test_get_gotify_never_returns_tokens(monkeypatch):
    _clear_gotify_env(monkeypatch)
    pool, _ = _make_config_pool({"gotify_url": "http://g.local", "gotify_app_token": "s3cret"})
    _override(pool)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/settings/gotify")
    app.dependency_overrides = {}
    data = resp.json()
    assert "s3cret" not in resp.text
    assert data["url"] == "http://g.local"
    assert data["configured"] is True
    assert data["app_token_set"] is True
    assert data["health_app_token_set"] is False


@pytest.mark.asyncio
async def test_gotify_test_endpoint_uses_db_config(monkeypatch):
    _clear_gotify_env(monkeypatch)
    pool, _ = _make_config_pool({"gotify_url": "http://g.local", "gotify_app_token": "dbtok"})
    _override(pool)
    mock_client = _mock_post_ok()
    with patch("app.backends.gotify.httpx.AsyncClient", return_value=mock_client):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post("/api/settings/gotify/test")
    app.dependency_overrides = {}
    assert resp.status_code == 200
    assert mock_client.post.call_args.kwargs["headers"] == {"X-Gotify-Key": "dbtok"}


@pytest.mark.asyncio
async def test_gotify_test_endpoint_422_when_unconfigured(monkeypatch):
    _clear_gotify_env(monkeypatch)
    pool, _ = _make_config_pool({})
    _override(pool)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post("/api/settings/gotify/test")
    app.dependency_overrides = {}
    assert resp.status_code == 422



@pytest.mark.asyncio
async def test_token_not_in_url_so_errors_do_not_leak_it():
    """httpx error messages include the request URL; the token must not be in it."""
    backend = GotifyBackend("http://g.local", "s3cret-token")
    mock_client = _mock_post_ok()
    with patch("app.backends.gotify.httpx.AsyncClient", return_value=mock_client):
        await backend.send_test()
    args, kwargs = mock_client.post.call_args
    assert "s3cret-token" not in args[0]
    assert "params" not in kwargs
