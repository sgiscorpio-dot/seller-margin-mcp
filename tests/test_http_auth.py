"""Tests for HTTP Streamable MCP endpoint, Creem webhook auth, and 3/day free-tier HTTP 429 rate limiting."""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from db import get_api_key_record
from server import create_http_app


def _mcp_tool_call_payload(
    req_id: int = 1,
    tool_name: str = "calc_platform_margin",
    arguments: dict | None = None,
) -> dict:
    if arguments is None:
        arguments = {
            "platform": "amazon_fba",
            "price": 45.0,
            "cost": 11.0,
            "shipping_cost": 2.0,
            "ad_spend": 8.0,
            "region": "US",
        }
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "method": "tools/call",
        "params": {
            "name": tool_name,
            "arguments": arguments,
        },
    }


def _sign_creem_payload(payload: dict, secret: str) -> tuple[bytes, str]:
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    sig = hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    return raw, sig


def test_health_endpoint() -> None:
    app = create_http_app()
    with TestClient(app) as client:
        resp = client.get("/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["service"] == "seller-margin-mcp"


def test_free_tier_rate_limit_enforced_with_429(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DB_PATH", str(tmp_path / "rate_limit.db"))
    monkeypatch.setenv("FREE_DAILY_LIMIT", "3")
    monkeypatch.setenv("UPGRADE_URL", "https://www.creem.io/checkout/seller-margin-pro")

    app = create_http_app()
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "X-Forwarded-For": "203.0.113.77",
    }

    with TestClient(app) as client:
        # Discovery (tools/list) must NOT burn daily free quota
        list_resp = client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 0, "method": "tools/list", "params": {}},
            headers=headers,
        )
        assert list_resp.status_code == 200, list_resp.text
        assert list_resp.headers.get("X-SellerMargin-Remaining-Free-Calls") == "3"

        # 3 allowed tool calls per day
        for i in range(1, 4):
            resp = client.post("/mcp", json=_mcp_tool_call_payload(i), headers=headers)
            assert resp.status_code == 200, resp.text
            assert resp.headers.get("X-SellerMargin-Tier") == "free"
            assert resp.headers.get("X-SellerMargin-Remaining-Free-Calls") == str(3 - i)

        # 4th call returns HTTP 429
        blocked = client.post("/mcp", json=_mcp_tool_call_payload(4), headers=headers)
        assert blocked.status_code == 429
        body = blocked.json()
        assert body["error"]["code"] == -32029
        assert "Free daily limit reached" in body["error"]["message"]
        assert "https://www.creem.io/checkout/seller-margin-pro" in body["error"]["message"]


def test_compare_platform_margins_over_mcp_http(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DB_PATH", str(tmp_path / "compare_mcp.db"))
    monkeypatch.setenv("DEV_MODE", "true")

    app = create_http_app()
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "Authorization": "Bearer test-pro-key",
    }

    payload = _mcp_tool_call_payload(
        req_id=10,
        tool_name="compare_platform_margins",
        arguments={"price": 39.99, "cost": 9.0, "shipping_cost": 4.5},
    )
    with TestClient(app) as client:
        resp = client.post("/mcp", json=payload, headers=headers)
        assert resp.status_code == 200, resp.text
        assert resp.headers.get("X-SellerMargin-Tier") == "pro"
        text = resp.text
        assert "Shopify" in text
        assert "Amazon FBA" in text
        assert "TikTok Shop" in text
        assert "markdown_table" in text


def test_dev_mode_pro_key_bypasses_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DB_PATH", str(tmp_path / "pro_key.db"))
    monkeypatch.setenv("DEV_MODE", "true")
    monkeypatch.setenv("FREE_DAILY_LIMIT", "1")

    app = create_http_app()
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "Authorization": "Bearer test-pro-key",
    }

    with TestClient(app) as client:
        for i in range(1, 5):
            resp = client.post("/mcp", json=_mcp_tool_call_payload(i), headers=headers)
            assert resp.status_code == 200, resp.text
            assert resp.headers.get("X-SellerMargin-Tier") == "pro"


def test_query_param_pro_key_accepted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DB_PATH", str(tmp_path / "query_key.db"))
    monkeypatch.setenv("DEV_MODE", "true")

    app = create_http_app()
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }

    with TestClient(app) as client:
        resp = client.post("/mcp?api_key=test-pro-key", json=_mcp_tool_call_payload(1), headers=headers)
        assert resp.status_code == 200, resp.text
        assert resp.headers.get("X-SellerMargin-Tier") == "pro"


def test_invalid_api_key_returns_401(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DB_PATH", str(tmp_path / "invalid_key.db"))
    monkeypatch.setenv("DEV_MODE", "false")

    app = create_http_app()
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "Authorization": "Bearer sm_live_nonexistent_key",
    }

    with TestClient(app) as client:
        resp = client.post("/mcp", json=_mcp_tool_call_payload(1), headers=headers)
        assert resp.status_code == 401
        assert "Invalid API key" in resp.json()["error"]["message"]


def test_creem_webhook_rejects_invalid_signature(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DB_PATH", str(tmp_path / "creem_sig.db"))
    monkeypatch.setenv("CREEM_WEBHOOK_SECRET", "whsec_test_secret_123")

    app = create_http_app()
    payload = {"eventType": "subscription.active", "object": {"id": "sub_001"}}

    with TestClient(app) as client:
        resp = client.post(
            "/webhooks/creem",
            content=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "creem-signature": "bad_sig"},
        )
        assert resp.status_code == 401


def test_creem_webhook_lifecycle_activate_and_disable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "creem_lifecycle.db"
    secret = "whsec_creem_super_secret"
    monkeypatch.setenv("DB_PATH", str(db_file))
    monkeypatch.setenv("CREEM_WEBHOOK_SECRET", secret)
    monkeypatch.setenv("DEV_MODE", "false")

    app = create_http_app()
    mcp_headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }

    with TestClient(app) as client:
        activate_payload = {
            "eventType": "subscription.active",
            "object": {
                "id": "sub_creem_1001",
                "customer": {"email": "seller@example.com"},
                "product": {"name": "Seller Margin Pro Monthly"},
            },
        }
        raw_act, sig_act = _sign_creem_payload(activate_payload, secret)
        wh_resp = client.post(
            "/webhooks/creem",
            content=raw_act,
            headers={"Content-Type": "application/json", "creem-signature": sig_act},
        )
        assert wh_resp.status_code == 200, wh_resp.text
        wh_data = wh_resp.json()
        assert wh_data["action"] == "activated"
        api_key = wh_data["api_key"]
        assert api_key.startswith("sm_live_")

        record = get_api_key_record(api_key, db_path=db_file)
        assert record is not None
        assert record["status"] == "active"

        ok_resp = client.post(
            "/mcp",
            json=_mcp_tool_call_payload(1),
            headers={**mcp_headers, "Authorization": f"Bearer {api_key}"},
        )
        assert ok_resp.status_code == 200, ok_resp.text
        assert ok_resp.headers.get("X-SellerMargin-Tier") == "pro"

        cancel_payload = {
            "eventType": "subscription.canceled",
            "object": {"id": "sub_creem_1001"},
        }
        raw_can, sig_can = _sign_creem_payload(cancel_payload, secret)
        cancel_resp = client.post(
            "/webhooks/creem",
            content=raw_can,
            headers={"Content-Type": "application/json", "creem-signature": sig_can},
        )
        assert cancel_resp.status_code == 200
        assert cancel_resp.json()["disabled_count"] == 1

        denied = client.post(
            "/mcp",
            json=_mcp_tool_call_payload(2),
            headers={**mcp_headers, "Authorization": f"Bearer {api_key}"},
        )
        assert denied.status_code == 401
        assert "disabled" in denied.json()["error"]["message"]
