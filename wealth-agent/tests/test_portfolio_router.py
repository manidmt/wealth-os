from __future__ import annotations

import json
import os
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("OPENAI_API_KEY", "test-key")
os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_ANON_KEY", "test-anon-key")

from app.main import app  # noqa: E402
from app.routers.portfolio import clear_radar_cache  # noqa: E402
from app.tools.financial_tools import TOOLS_SCHEMA, dispatch_tool  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_cache():
    clear_radar_cache()
    yield
    clear_radar_cache()


def _sample_portfolio() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "id": "pos-rv",
                "asset_name": "iShares Core MSCI World",
                "ticker": "IWDA.AS",
                "isin": "IE00B4L5Y983",
                "asset_type": "etf",
                "quantity": 100.0,
                "current_price": 90.0,
                "avg_cost": 70.0,
                "fx_to_eur": 1.0,
                "alloc_role": "core",
                "alloc_sleeve": "rv",
                "frozen": False,
                "btc_proxy": False,
            },
            {
                "id": "pos-rf",
                "asset_name": "Xtrackers Overnight Rate",
                "ticker": "XEON.DE",
                "isin": "LU0290358497",
                "asset_type": "etf",
                "quantity": 10.0,
                "current_price": 100.0,
                "avg_cost": 98.0,
                "fx_to_eur": 1.0,
                "alloc_role": "core",
                "alloc_sleeve": "rf",
                "frozen": False,
                "btc_proxy": False,
            },
        ]
    )


def test_radar_requires_bearer_token():
    client = TestClient(app)
    resp = client.get("/api/portfolio/radar")
    assert resp.status_code == 401


@patch("app.routers.portfolio._authenticated_user_id", return_value=None)
def test_rebalance_rejects_invalid_token(_mock_auth):
    client = TestClient(app)
    resp = client.get(
        "/api/portfolio/rebalance-proposal",
        headers={"Authorization": "Bearer invalid-jwt"},
    )
    assert resp.status_code == 401


@patch("app.routers.portfolio.pr.get_portfolio_radar")
@patch("app.routers.portfolio.load_table")
@patch("app.routers.portfolio.get_supabase_client")
@patch("app.routers.portfolio._authenticated_user_id", return_value="user-123")
def test_radar_endpoint_caches_and_supports_refresh(
    _mock_auth,
    mock_sb,
    mock_load_table,
    mock_radar,
):
    mock_sb.return_value = MagicMock()
    mock_load_table.return_value = _sample_portfolio()
    mock_radar.return_value = {
        "asOf": "2026-12-03",
        "includeWatchlist": True,
        "daysFilings": 14,
        "watchlistBackend": "supabase",
        "tickers": [{"ticker": "IWDA.AS", "anomaly2Sigma": False}],
        "anomalies": [],
        "targetAlerts": [],
        "recentFilings": [],
    }

    client = TestClient(app)
    headers = {"Authorization": "Bearer valid-jwt"}

    first = client.get("/api/portfolio/radar", headers=headers)
    assert first.status_code == 200
    assert first.json()["cached"] is False
    assert mock_radar.call_count == 1
    mock_sb.assert_called_with("valid-jwt")

    second = client.get("/api/portfolio/radar", headers=headers)
    assert second.status_code == 200
    assert second.json()["cached"] is True
    assert mock_radar.call_count == 1

    refreshed = client.get("/api/portfolio/radar?refresh=true", headers=headers)
    assert refreshed.status_code == 200
    assert refreshed.json()["cached"] is False
    assert mock_radar.call_count == 2


@patch("app.routers.portfolio.rp.load_allocation_settings")
@patch("app.routers.portfolio.pw.load_plans", return_value=[])
@patch("app.routers.portfolio.rp.load_all_lots")
@patch("app.routers.portfolio.load_table")
@patch("app.routers.portfolio.get_supabase_client")
@patch("app.routers.portfolio._authenticated_user_id", return_value="user-123")
def test_rebalance_post_endpoint_returns_fifo_and_contribution_split(
    _mock_auth,
    mock_sb,
    mock_load_table,
    mock_lots,
    _mock_plans,
    mock_settings,
):
    mock_sb.return_value = MagicMock()
    mock_load_table.side_effect = [_sample_portfolio(), pd.DataFrame()]
    mock_lots.return_value = [
        {
            "id": "lot-1",
            "position_id": "pos-rv",
            "date": "2025-01-10",
            "quantity": 100.0,
            "price": 70.0,
            "created_at": "2025-01-10T10:00:00Z",
        }
    ]
    mock_settings.return_value = {
        "target_rv": 65.0,
        "target_rf": 10.0,
        "target_gold": 12.0,
        "target_btc": 13.0,
        "satellite_cap_pct": 15.0,
        "emergency_target_eur": 9000.0,
        "band_pts": 5.0,
        "ritual_month": 1,
        "source": "supabase",
    }

    client = TestClient(app)
    resp = client.post(
        "/api/portfolio/rebalance-proposal",
        headers={"Authorization": "Bearer valid-jwt"},
        json={"new_cash_eur": 1000.0, "band_pct": 5.0, "prior_realized_gain_eur": 0.0},
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["contributionMode"]["newCashEur"] == 1000.0
    assert payload["rebalanceSellMode"]["hasOverweightBeyondBand"] is True
    sells = payload["rebalanceSellMode"]["sellProposals"]
    assert len(sells) == 1
    assert sells[0]["ticker"] == "IWDA.AS"
    assert sells[0]["estimatedIrpfTaxEur"] > 0


def test_chat_tools_schema_and_dispatch_include_radar_and_rebalance():
    names = {entry["function"]["name"] for entry in TOOLS_SCHEMA}
    assert {"get_cash_summary", "get_watchlist", "get_portfolio_radar", "get_rebalance_proposal"} <= names

    movements = pd.DataFrame(columns=["date", "type", "category", "amount"])
    reb_json = dispatch_tool(
        "get_rebalance_proposal",
        {"new_cash_eur": 500.0, "band_pct": 5.0},
        movements,
        _sample_portfolio(),
        df_cash=pd.DataFrame(),
    )
    reb = json.loads(reb_json)
    assert reb["contributionMode"]["newCashEur"] == 500.0
    assert reb["rebalanceSellMode"]["hasOverweightBeyondBand"] is True
