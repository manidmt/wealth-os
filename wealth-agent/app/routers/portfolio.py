"""Endpoints HTTP autenticados de Radar de Cartera/SEC y Rebalanceo FIFO Español."""

from __future__ import annotations

from datetime import date, timedelta
import time
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field

from app.routers.chat import _authenticated_user_id
from app.services.data_service import get_supabase_client, load_table
from app.tools import cashflow_runway as cr
from app.tools import portfolio_radar as pr
from app.tools import portfolio_writes as pw
from app.tools import rebalance_proposal as rp

router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])

RADAR_CACHE_TTL_SECONDS = 120.0
_radar_cache: dict[tuple[str, bool, int], tuple[float, dict[str, Any]]] = {}


def clear_radar_cache() -> None:
    _radar_cache.clear()


def _extract_bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


def require_authenticated_user(
    authorization: str | None = Header(default=None),
) -> tuple[str, str]:
    token = _extract_bearer_token(authorization)
    user_id = _authenticated_user_id(token)
    if not token or not user_id:
        raise HTTPException(status_code=401, detail="No autorizado")
    return user_id, token


class RebalanceProposalRequest(BaseModel):
    new_cash_eur: float | None = Field(default=None, ge=0.0)
    band_pct: float = Field(default=5.0, ge=0.0, le=50.0)
    custom_targets: dict[str, float] | None = None
    prior_realized_gain_eur: float = Field(default=0.0, ge=0.0)


def _compute_rebalance_proposal(
    *,
    user_id: str,
    token: str,
    new_cash_eur: float | None,
    band_pct: float,
    custom_targets: dict[str, float] | None,
    prior_realized_gain_eur: float,
) -> dict[str, Any]:
    supabase = get_supabase_client(token)
    df_portfolio = load_table(supabase, "portfolio_positions", user_id)
    df_cash = load_table(supabase, "cash_accounts", user_id)
    lots = rp.load_all_lots(supabase, user_id)
    plans = pw.load_plans(supabase, user_id)
    settings = rp.load_allocation_settings(supabase, user_id)
    return rp.build_rebalance_proposal(
        df_portfolio,
        lots=lots,
        df_cash=df_cash,
        plans=plans,
        allocation_settings=settings,
        new_cash_eur=new_cash_eur,
        band_pct=band_pct,
        custom_targets=custom_targets,
        prior_realized_gain_eur=prior_realized_gain_eur,
    )


@router.get("/radar")
def get_radar_endpoint(
    include_watchlist: bool = Query(default=True),
    days_filings: int = Query(default=14, ge=1, le=365),
    refresh: bool = Query(default=False),
    auth: tuple[str, str] = Depends(require_authenticated_user),
) -> dict[str, Any]:
    user_id, token = auth
    cache_key = (user_id, bool(include_watchlist), int(days_filings))
    now = time.monotonic()

    if not refresh:
        cached_entry = _radar_cache.get(cache_key)
        if cached_entry and (now - cached_entry[0]) < RADAR_CACHE_TTL_SECONDS:
            return {**cached_entry[1], "cached": True}

    supabase = get_supabase_client(token)
    df_portfolio = load_table(supabase, "portfolio_positions", user_id)
    result = pr.get_portfolio_radar(
        df_portfolio,
        client=supabase,
        owner_id=user_id,
        include_watchlist=include_watchlist,
        days_filings=days_filings,
    )
    _radar_cache[cache_key] = (now, result)
    return {**result, "cached": False}


@router.get("/rebalance-proposal")
def get_rebalance_proposal_endpoint(
    new_cash_eur: float | None = Query(default=None, ge=0.0),
    band_pct: float = Query(default=5.0, ge=0.0, le=50.0),
    prior_realized_gain_eur: float = Query(default=0.0, ge=0.0),
    auth: tuple[str, str] = Depends(require_authenticated_user),
) -> dict[str, Any]:
    user_id, token = auth
    return _compute_rebalance_proposal(
        user_id=user_id,
        token=token,
        new_cash_eur=new_cash_eur,
        band_pct=band_pct,
        custom_targets=None,
        prior_realized_gain_eur=prior_realized_gain_eur,
    )


@router.post("/rebalance-proposal")
def post_rebalance_proposal_endpoint(
    body: RebalanceProposalRequest,
    auth: tuple[str, str] = Depends(require_authenticated_user),
) -> dict[str, Any]:
    user_id, token = auth
    return _compute_rebalance_proposal(
        user_id=user_id,
        token=token,
        new_cash_eur=body.new_cash_eur,
        band_pct=body.band_pct,
        custom_targets=body.custom_targets,
        prior_realized_gain_eur=body.prior_realized_gain_eur,
    )


@router.get("/cashflow-runway")
def get_cashflow_runway_endpoint(
    horizon_days: int = Query(default=45, ge=7, le=120),
    safety_buffer_eur: float | None = Query(default=None, ge=0.0),
    extra_planned_outflow_eur: float = Query(default=0.0, ge=0.0),
    auth: tuple[str, str] = Depends(require_authenticated_user),
) -> dict[str, Any]:
    user_id, token = auth
    supabase = get_supabase_client(token)
    df_movements = load_table(supabase, "movements", user_id)
    df_cash = load_table(supabase, "cash_accounts", user_id)
    plans = pw.load_plans(supabase, user_id)
    since_iso = (date.today() - timedelta(days=185)).isoformat()
    contribs = cr.load_plan_contributions_recent(supabase, user_id, since_iso=since_iso)
    overrides = cr.load_recurring_overrides(supabase, user_id)
    return cr.build_cashflow_runway(
        df_movements,
        df_cash,
        plans=plans,
        plan_contributions=contribs,
        recurring_overrides=overrides,
        horizon_days=horizon_days,
        safety_buffer_eur=safety_buffer_eur,
        extra_planned_outflow_eur=extra_planned_outflow_eur,
    )
