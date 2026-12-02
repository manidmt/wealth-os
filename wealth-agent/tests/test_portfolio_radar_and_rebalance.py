from datetime import date
import json
import stat

import httpx
import pandas as pd
import pytest

from app import mcp_server
from app.tools import portfolio_radar as pr
from app.tools import rebalance_proposal as rp


# ─── 1. Watchlist (Supabase + Fallback JSON local seguro) ─────────────────────


class MissingTableClient:
    def table(self, name):
        raise RuntimeError("PGRST205: Could not find the table 'public.watchlist_items' in the schema cache")

    def rpc(self, name, params):
        raise RuntimeError(f"PGRST202: Could not find the function public.{name}")


class FakeWatchlistSupabase:
    def __init__(self, rows=None):
        self.rows = list(rows or [])
        self.rpc_calls = []

    def table(self, name):
        assert name == "watchlist_items"
        outer = self

        class Q:
            def select(self, *_):
                return self

            def eq(self, *_):
                return self

            def order(self, *_):
                return self

            def execute(self):
                return type("R", (), {"data": outer.rows})()

        return Q()

    def rpc(self, name, params):
        self.rpc_calls.append((name, params))

        class Q:
            def execute(self_inner):
                if name == "mcp_upsert_watchlist_item":
                    return type("R", (), {
                        "data": {
                            "applied": True,
                            "after": {
                                "ticker": params["p_ticker"],
                                "name": params["p_name"],
                                "asset_class": params["p_asset_class"],
                                "target_buy_price": params["p_target_buy_price"],
                                "currency": params["p_currency"],
                                "notes": params["p_notes"],
                                "cik": params["p_cik"],
                            },
                        }
                    })()
                return type("R", (), {"data": {"applied": True}})()

        return Q()


def test_watchlist_falls_back_to_local_json_with_0600_permissions(tmp_path):
    local_file = tmp_path / "wealth-os" / "watchlist.json"
    client = MissingTableClient()

    up = pr.upsert_watchlist(
        client,
        "owner-1",
        ticker="msft",
        name="Microsoft Corp",
        asset_class="stock",
        target_buy_price=385.5,
        currency="usd",
        notes="Comprar si corrige a soporte",
        cik="789019",
        allow_supabase_write=True,
        local_path=local_file,
    )

    assert up["applied"] is True
    assert up["backend"] == "local_json"
    assert up["item"]["ticker"] == "MSFT"
    assert up["item"]["cik"] == "0000789019"
    assert local_file.is_file()
    assert stat.S_IMODE(local_file.stat().st_mode) & 0o077 == 0

    loaded = pr.load_watchlist(client, "owner-1", local_path=local_file)
    assert loaded["backend"] == "local_json"
    assert len(loaded["items"]) == 1
    assert loaded["items"][0]["targetBuyPrice"] == 385.5

    rem = pr.remove_watchlist(client, "owner-1", ticker="MSFT", allow_supabase_write=True, local_path=local_file)
    assert rem["applied"] is True and rem["removed"] == "MSFT"
    assert pr.load_watchlist(client, "owner-1", local_path=local_file)["items"] == []


def test_watchlist_merges_supabase_and_local_without_duplicates(tmp_path):
    local_file = tmp_path / "watchlist.json"
    pr.upsert_watchlist(ticker="ASML.AS", name="ASML Local", target_buy_price=600, currency="EUR", local_path=local_file)
    pr.upsert_watchlist(ticker="AAPL", name="Apple Local", target_buy_price=180, currency="USD", local_path=local_file)

    supa = FakeWatchlistSupabase([
        {"ticker": "AAPL", "name": "Apple Inc.", "asset_class": "stock", "target_buy_price": 195, "currency": "USD", "notes": "Supabase wins", "cik": "0000320193"},
    ])
    merged = pr.load_watchlist(supa, "owner-1", local_path=local_file)

    assert merged["backend"] == "supabase"
    assert [i["ticker"] for i in merged["items"]] == ["AAPL", "ASML.AS"]
    aapl = merged["items"][0]
    assert aapl["targetBuyPrice"] == 195.0 and aapl["source"] == "supabase"
    assert merged["items"][1]["source"] == "local_json"


# ─── 2. Métricas de Mercado, Anomalías 2σ y SEC EDGAR 8-K/10-Q/10-K ──────────


def test_compute_price_metrics_detects_2sigma_anomaly_and_target_distance():
    # 20 días tranquilos oscilando ~±0.5% alrededor de 100, seguidos de caída brusca a 93 (-7%)
    calm = [100.0 if i % 2 == 0 else 100.5 for i in range(20)]
    shock_down = calm + [93.0]

    m = pr.compute_price_metrics(
        shock_down,
        current_price=93.0,
        high_52w=110.0,
        currency="USD",
        target_buy_price=95.0,
    )

    assert m["price"] == 93.0
    assert m["ret1dPct"] < -6.0
    assert m["vol20dPct"] > 0
    assert m["zScore1d"] >= 2.0
    assert m["anomaly2Sigma"] is True
    assert m["anomalyDirection"] == "down"
    assert m["dist52wHighPct"] == round(((93.0 / 110.0) - 1.0) * 100, 2)
    assert m["atOrBelowTarget"] is True
    assert m["distTargetBuyPct"] == round(((93.0 / 95.0) - 1.0) * 100, 2)


def test_compute_price_metrics_does_not_flag_normal_daily_move():
    # Oscilación regular del ±1%, último día +0.8% (< 1σ)
    closes = [100.0 * (1.01 if i % 2 else 1.0) for i in range(20)] + [100.8]
    m = pr.compute_price_metrics(closes, target_buy_price=90.0)

    assert m["anomaly2Sigma"] is False
    assert m["zScore1d"] < 2.0
    assert m["atOrBelowTarget"] is False


def test_portfolio_radar_fetches_quotes_and_sec_8k_with_httpx_mock_and_caches_tickers(tmp_path):
    watchlist_file = tmp_path / "watchlist.json"
    sec_cache_file = tmp_path / "sec_company_tickers.json"

    pr.upsert_watchlist(
        ticker="MSFT",
        name="Microsoft",
        asset_class="stock",
        target_buy_price=400.0,
        currency="USD",
        local_path=watchlist_file,
    )

    portfolio = pd.DataFrame([
        {
            "id": "p1",
            "asset_name": "Apple Inc",
            "ticker": "AAPL",
            "isin": "US0378331005",
            "asset_type": "stock",
            "quantity": 10.0,
            "current_price": 220.0,
            "avg_cost": 150.0,
            "fx_to_eur": 0.92,
        },
        {
            "id": "p2",
            "asset_name": "MSCI World",
            "ticker": "IWDA.AS",
            "isin": "IE00B4L5Y983",
            "asset_type": "etf",
            "quantity": 50.0,
            "current_price": 100.0,
            "avg_cost": 80.0,
            "fx_to_eur": 1.0,
        },
        {
            "id": "p3",
            "asset_name": "Efectivo Trade Republic",
            "ticker": None,
            "isin": None,
            "asset_type": "broker_cash",
            "quantity": 500.0,
            "current_price": 1.0,
            "avg_cost": 1.0,
            "fx_to_eur": 1.0,
        },
    ])

    sec_calls = {"tickers": 0, "submissions": []}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "sec.gov" in url:
            # Verifica que enviamos un User-Agent reglamentario a la SEC
            ua = request.headers.get("User-Agent", "")
            assert "@" in ua and "WealthOS" in ua

        if url == pr.SEC_TICKERS_URL:
            sec_calls["tickers"] += 1
            return httpx.Response(200, json={
                "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
                "1": {"cik_str": 789019, "ticker": "MSFT", "title": "MICROSOFT CORP"},
                "2": {"cik_str": 1045810, "ticker": "NVDA", "title": "NVIDIA CORP"},
            })

        if "CIK0000320193.json" in url:
            sec_calls["submissions"].append("AAPL")
            return httpx.Response(200, json={
                "filings": {
                    "recent": {
                        "form": ["8-K", "4", "10-K", "8-K"],
                        "filingDate": ["2026-11-28", "2026-11-29", "2026-11-20", "2026-09-01"],
                        "accessionNumber": [
                            "0000320193-26-000099",
                            "0000320193-26-000100",
                            "0000320193-26-000088",
                            "0000320193-26-000050",
                        ],
                        "primaryDocument": ["aapl-8k.htm", "form4.xml", "aapl-10k.htm", "old-8k.htm"],
                        "primaryDocDescription": ["8-K", "FORM 4", "10-K", "8-K"],
                        "items": ["2.02,5.02,9.01", "", "", "1.01"],
                    }
                }
            })

        if "CIK0000789019.json" in url:
            sec_calls["submissions"].append("MSFT")
            return httpx.Response(200, json={
                "filings": {
                    "recent": {
                        "form": ["8-K"],
                        "filingDate": ["2026-11-30"],
                        "accessionNumber": ["0000789019-26-000012"],
                        "primaryDocument": ["msft-deal.htm"],
                        "primaryDocDescription": "Current report",
                        "items": ["1.01"],
                    }
                }
            })

        if "/v8/finance/chart/AAPL" in url:
            # Movimiento anómalo +8% en último día sobre serie estable
            closes = [200.0 if i % 2 == 0 else 201.0 for i in range(20)] + [217.0]
            return httpx.Response(200, json={
                "chart": {
                    "result": [{
                        "meta": {"symbol": "AAPL", "currency": "USD", "regularMarketPrice": 217.0, "fiftyTwoWeekHigh": 230.0},
                        "indicators": {"quote": [{"close": closes, "high": closes}]},
                    }]
                }
            })

        if "/v8/finance/chart/MSFT" in url:
            closes = [390.0 if i % 2 == 0 else 394.0 for i in range(20)] + [392.0]
            return httpx.Response(200, json={
                "chart": {
                    "result": [{
                        "meta": {"symbol": "MSFT", "currency": "USD", "regularMarketPrice": 392.0, "fiftyTwoWeekHigh": 450.0},
                        "indicators": {"quote": [{"close": closes, "high": closes}]},
                    }]
                }
            })

        if "/v8/finance/chart/IWDA.AS" in url:
            closes = [100.0 + (i * 0.1) for i in range(21)]
            return httpx.Response(200, json={
                "chart": {
                    "result": [{
                        "meta": {"symbol": "IWDA.AS", "currency": "EUR", "regularMarketPrice": closes[-1], "fiftyTwoWeekHigh": 105.0},
                        "indicators": {"quote": [{"close": closes, "high": closes}]},
                    }]
                }
            })

        raise AssertionError(f"URL inesperada en mock: {url}")

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as http_client:
        radar = pr.get_portfolio_radar(
            portfolio,
            client=MissingTableClient(),
            owner_id="owner-1",
            include_watchlist=True,
            days_filings=14,
            http_client=http_client,
            local_watchlist_path=watchlist_file,
            sec_tickers_cache_path=sec_cache_file,
            today=date(2026, 12, 2),
        )

        # Segunda llamada: debe reutilizar la caché en disco de company_tickers.json
        pr.get_portfolio_radar(
            portfolio,
            client=MissingTableClient(),
            owner_id="owner-1",
            include_watchlist=False,
            days_filings=14,
            http_client=http_client,
            local_watchlist_path=watchlist_file,
            sec_tickers_cache_path=sec_cache_file,
            today=date(2026, 12, 2),
        )

    assert sec_calls["tickers"] == 1  # cacheado en disco tras la 1ª llamada
    # NVDA no está ni en cartera ni en watchlist → jamás se consulta en SEC EDGAR; IWDA.AS tampoco
    assert set(sec_calls["submissions"]) == {"AAPL", "MSFT"}
    assert [t["ticker"] for t in radar["tickers"]] == ["IWDA.AS", "AAPL", "MSFT"]

    # Anomalía 2σ detectada en AAPL
    assert len(radar["anomalies"]) == 1
    assert radar["anomalies"][0]["ticker"] == "AAPL"
    assert radar["anomalies"][0]["direction"] == "up"

    # Alerta de precio objetivo en MSFT (390 <= 400)
    assert len(radar["targetAlerts"]) == 1
    assert radar["targetAlerts"][0]["ticker"] == "MSFT"

    # Filings SEC filtrados a últimos 14 días y solo 8-K/10-Q/10-K (excluye Form 4 y 8-K de septiembre)
    assert len(radar["recentFilings"]) == 3
    msft_8k = radar["recentFilings"][0]
    assert msft_8k["ticker"] == "MSFT" and msft_8k["form"] == "8-K"
    assert msft_8k["items"] == ["1.01"]
    assert any("acuerdo definitivo material" in d for d in msft_8k["itemDescriptions"])
    assert msft_8k["url"] == "https://www.sec.gov/Archives/edgar/data/789019/000078901926000012/msft-deal.htm"

    aapl_8k = next(f for f in radar["recentFilings"] if f["ticker"] == "AAPL" and f["form"] == "8-K")
    assert aapl_8k["items"] == ["2.02", "5.02", "9.01"]
    assert any("Resultados operativos" in d for d in aapl_8k["itemDescriptions"])
    assert any("directivos" in d for d in aapl_8k["itemDescriptions"])
    assert aapl_8k["url"] == "https://www.sec.gov/Archives/edgar/data/320193/000032019326000099/aapl-8k.htm"


# ─── 3. Fiscalidad FIFO Española, Cosecha de Pérdidas y Neteo de Aportación ───


def test_spanish_irpf_savings_tax_brackets_and_prior_gains():
    # Primer tramo puro (19% hasta 6.000€)
    t1 = rp.calculate_spanish_irpf_savings_tax(5_000.0)
    assert t1["estimatedTaxEur"] == 950.0
    assert t1["effectiveTaxRatePct"] == 19.0

    # Cruza 6.000€: 6.000 * 19% (1.140) + 4.000 * 21% (840) = 1.980€
    t2 = rp.calculate_spanish_irpf_savings_tax(10_000.0)
    assert t2["estimatedTaxEur"] == 1_980.0
    assert len(t2["bracketsApplied"]) == 2

    # Con 5.000€ de plusvalías ya realizadas antes en el año:
    # 1.000€ van al 19% (190€) y 3.000€ van al 21% (630€) = 820€
    t3 = rp.calculate_spanish_irpf_savings_tax(4_000.0, prior_realized_gain_eur=5_000.0)
    assert t3["estimatedTaxEur"] == 820.0

    # Cruza 50.000€ (tramo del 23%)
    t4 = rp.calculate_spanish_irpf_savings_tax(60_000.0)
    expected = 6_000 * 0.19 + 44_000 * 0.21 + 10_000 * 0.23
    assert t4["estimatedTaxEur"] == round(expected, 2)


def test_simulate_fifo_sale_consumes_oldest_lots_first():
    position = {
        "id": "pos-btc",
        "asset_name": "Bitcoin",
        "ticker": "BTC",
        "asset_type": "crypto",
        "quantity": 3.0,
        "current_price": 80_000.0,
        "avg_cost": 40_000.0,
        "fx_to_eur": 1.0,
    }
    # Desordenados a propósito para probar que el motor ordena por fecha FIFO ascendente
    lots = [
        {"id": "lot-new", "date": "2026-06-01", "quantity": 1.0, "price": 70_000.0},
        {"id": "lot-old", "date": "2023-01-15", "quantity": 1.0, "price": 20_000.0},
        {"id": "lot-mid", "date": "2024-05-10", "quantity": 1.0, "price": 30_000.0},
    ]

    # Queremos vender 120.000€ a precio actual de 80.000€ → 1,5 BTC
    # Por FIFO español salen: 1,0 BTC de lot-old (coste 20k) + 0,5 BTC de lot-mid (coste 15k); lot-new intacto
    sim = rp.simulate_fifo_sale(position, lots, 120_000.0, today=date(2026, 12, 2))

    assert sim["totalUnitsSold"] == 1.5
    assert [l["lotId"] for l in sim["fifoLots"]] == ["lot-old", "lot-mid"]
    assert sim["fifoLots"][0]["disposition"] == "full"
    assert sim["fifoLots"][0]["quantitySold"] == 1.0
    assert sim["fifoLots"][0]["gainLossEur"] == 60_000.0
    assert sim["fifoLots"][1]["disposition"] == "partial"
    assert sim["fifoLots"][1]["quantitySold"] == 0.5
    assert sim["fifoLots"][1]["quantityRemaining"] == 0.5
    assert sim["fifoLots"][1]["gainLossEur"] == 25_000.0

    # Ganancia total = 85.000€ → 6k*0.19 + 44k*0.21 + 35k*0.23 = 1.140 + 9.240 + 8.050 = 18.430€
    assert sim["netGainLossEur"] == 85_000.0
    assert sim["estimatedIrpfTaxEur"] == 18_430.0
    assert sim["netProceedsAfterTaxEur"] == 120_000.0 - 18_430.0


def test_simulate_fifo_loss_harvest_triggers_2_month_anti_application_warnings():
    position = {
        "id": "pos-stock",
        "asset_name": "ASML Holding",
        "ticker": "ASML.AS",
        "asset_type": "stock",
        "quantity": 10.0,
        "current_price": 600.0,
        "avg_cost": 780.0,
        "fx_to_eur": 1.0,
    }
    lots = [
        {"id": "l1", "date": "2026-03-01", "quantity": 5.0, "price": 800.0},
        # Compra hace menos de 2 meses respecto a 2026-12-02 → activa bloqueo anti-aplicación
        {"id": "l2", "date": "2026-11-10", "quantity": 5.0, "price": 760.0},
    ]

    sim = rp.simulate_fifo_sale(
        position,
        lots,
        3_000.0,  # 5 acciones a 600€ -> salen las 5 de l1 (coste 4.000€ -> minusvalía -1.000€)
        today=date(2026, 12, 2),
        active_plan_names=["DCA ASML"],
    )

    assert sim["taxOutcome"] == "tax_loss_harvest"
    assert sim["netGainLossEur"] == -1_000.0
    assert sim["estimatedIrpfTaxEur"] == 0.0
    assert sim["taxLossHarvestEur"] == 1_000.0
    assert sim["antiApplicationRule"]["applies"] is True
    assert sim["antiApplicationRule"]["recentPurchaseWithin2Months"] is True
    assert sim["antiApplicationRule"]["recentPurchaseDates"] == ["2026-11-10"]
    assert sim["antiApplicationRule"]["activeDcaPlanConflict"] is True
    assert any("2 meses" in w for w in sim["warnings"])


def test_rebalance_proposal_contribution_netting_and_overweight_fifo_end_to_end():
    # Cartera Core de 10.000€:
    # - RV: 5.000€ (50% vs objetivo 65% -> -15 pts infraponderado)
    # - RF:   500€ liquidez (5% vs objetivo 10% -> -5 pts)
    # - Gold: 1.500€ (15% vs objetivo 12% -> +3 pts dentro de banda ±5)
    # - BTC:  3.000€ (30% vs objetivo 13% -> +17 pts SOBREPONDERADO > banda 5%)
    portfolio = pd.DataFrame([
        {
            "id": "p-rv",
            "asset_name": "iShares Core MSCI World",
            "ticker": "IWDA.AS",
            "isin": "IE00B4L5Y983",
            "asset_type": "etf",
            "quantity": 50.0,
            "current_price": 100.0,
            "avg_cost": 80.0,
            "fx_to_eur": 1.0,
            "alloc_role": "core",
            "alloc_sleeve": "rv",
            "frozen": False,
        },
        {
            "id": "p-gold",
            "asset_name": "iShares Physical Gold",
            "ticker": "IGLN.L",
            "isin": "IE00B4ND3602",
            "asset_type": "etf",
            "quantity": 30.0,
            "current_price": 50.0,
            "avg_cost": 40.0,
            "fx_to_eur": 1.0,
            "alloc_role": "core",
            "alloc_sleeve": "gold",
            "frozen": False,
        },
        {
            "id": "p-btc",
            "asset_name": "Bitcoin",
            "ticker": "BTC",
            "isin": None,
            "asset_type": "crypto",
            "quantity": 0.05,
            "current_price": 60_000.0,
            "avg_cost": 25_000.0,
            "fx_to_eur": 1.0,
            "alloc_role": "core",
            "alloc_sleeve": "btc",
            "frozen": False,
        },
    ])
    cash = pd.DataFrame([
        {"name": "Colchón", "balance": 9_000.0, "cash_role": "emergency"},
        {"name": "Liquidez", "balance": 500.0, "cash_role": "liquidity"},
    ])
    lots = [
        {"id": "btc-1", "position_id": "p-btc", "date": "2023-06-01", "quantity": 0.02, "price": 20_000.0},
        {"id": "btc-2", "position_id": "p-btc", "date": "2024-11-01", "quantity": 0.03, "price": 28_333.3333},
    ]

    proposal = rp.build_rebalance_proposal(
        portfolio,
        lots=lots,
        df_cash=cash,
        new_cash_eur=1_000.0,
        band_pct=5.0,
        today=date(2026, 12, 2),
    )

    assert proposal["executable"] is False
    assert proposal["classificationMode"] == "explicit"
    assert proposal["emergencyCushion"]["missingEur"] == 0.0
    assert proposal["referencePortfolioEur"] == 10_000.0

    # Modo aportación (neteo): suma exactamente 1.000,00€, 0€ a BTC (sobreponderado) y 0€ a Gold (ya por encima del 12%)
    split = proposal["contributionMode"]["splitByBucketEur"]
    assert round(sum(split.values()), 2) == 1_000.0
    assert split["btc"] == 0.0
    assert split["gold"] == 0.0
    assert split["rv"] > split["rf"] > 0.0
    assert proposal["contributionMode"]["totalTaxImpactEur"] == 0.0

    # Modo rebalanceo con venta FIFO: solo BTC supera banda (+17 pts > 5 pts)
    sell_mode = proposal["rebalanceSellMode"]
    assert sell_mode["hasOverweightBeyondBand"] is True
    assert len(sell_mode["overweightAlerts"]) == 1
    alert = sell_mode["overweightAlerts"][0]
    assert alert["bucket"] == "btc"
    assert alert["trimToTargetEur"] == 1_700.0  # 3.000€ - 1.300€ (13% de 10.000€)

    btc_sale = sell_mode["sellProposals"][0]
    assert btc_sale["sellAmountEur"] == 1_700.0
    # 1.700€ a 60.000€/BTC = 0,02833333 BTC → consume todo btc-1 (0,02) + parte de btc-2 (0,00833333)
    assert [l["lotId"] for l in btc_sale["fifoLots"]] == ["btc-1", "btc-2"]
    assert btc_sale["fifoLots"][0]["disposition"] == "full"
    assert btc_sale["fifoLots"][1]["disposition"] == "partial"
    assert btc_sale["estimatedIrpfTaxEur"] > 0


def test_fund_position_includes_spanish_traspaso_deferral_hint():
    fund_pos = {
        "id": "p-fund",
        "asset_name": "Vanguard Global Stock Index Fund",
        "ticker": None,
        "isin": "IE00B03HD191",
        "asset_type": "fund",
        "quantity": 100.0,
        "current_price": 40.0,
        "avg_cost": 25.0,
        "fx_to_eur": 1.0,
    }
    sim = rp.simulate_fifo_sale(fund_pos, [], 1_000.0, today=date(2026, 12, 2))
    assert sim["traspasoEligible"] is True
    assert "TRASPASO" in sim["traspasoNote"]


# ─── 4. Integración y Privacidad de Auditoría en mcp_server.py ────────────────


def test_mcp_server_wires_watchlist_radar_and_rebalance_cleanly(monkeypatch, tmp_path):
    wl_path = tmp_path / "watchlist.json"
    audit_path = tmp_path / "audit.log"
    monkeypatch.setenv("WEALTH_WATCHLIST_PATH", str(wl_path))
    monkeypatch.setattr(mcp_server, "AUDIT_PATH", audit_path)
    monkeypatch.setattr(mcp_server, "_optional_reader", lambda: (None, None, False))

    portfolio = pd.DataFrame([
        {
            "id": "p1",
            "asset_name": "MSCI World",
            "ticker": "IWDA.AS",
            "isin": "IE00B4L5Y983",
            "asset_type": "etf",
            "quantity": 80.0,
            "current_price": 100.0,
            "avg_cost": 75.0,
            "fx_to_eur": 1.0,
        }
    ])
    movements = pd.DataFrame(columns=["date"])
    monkeypatch.setattr(mcp_server, "_load_frames", lambda: (movements, portfolio))
    monkeypatch.setattr(mcp_server, "_load_cash", lambda: pd.DataFrame())
    mcp_server.reset_cache()

    # Gestión de watchlist sin tocar Supabase y sin filtrar el precio objetivo al audit.log
    res_up = mcp_server.upsert_watchlist_item(ticker="nvda", name="NVIDIA", target_buy_price=112.34, notes="Secreto")
    assert res_up["applied"] is True and res_up["backend"] == "local_json"

    res_wl = mcp_server.get_watchlist()
    assert [i["ticker"] for i in res_wl["items"]] == ["NVDA"]

    # Propuesta determinista de rebalanceo desde MCP
    res_reb = mcp_server.get_rebalance_proposal(new_cash_eur=500.0, band_pct=5.0)
    assert res_reb["executable"] is False
    assert res_reb["contributionMode"]["newCashEur"] == 500.0
    assert round(sum(res_reb["contributionMode"]["splitByBucketEur"].values()), 2) == 500.0

    # Verifica que ni target_buy_price ni notes acabaron en el log de auditoría
    audit_content = audit_path.read_text(encoding="utf-8")
    assert "112.34" not in audit_content
    assert "Secreto" not in audit_content
    logged_tools = [json.loads(line)["tool"] for line in audit_content.strip().splitlines()]
    assert logged_tools == ["upsert_watchlist_item", "get_watchlist", "get_rebalance_proposal"]
