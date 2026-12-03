from __future__ import annotations

from datetime import date
import os
from unittest.mock import MagicMock, patch

import pandas as pd
from fastapi.testclient import TestClient

os.environ.setdefault("OPENAI_API_KEY", "test-key")
os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_ANON_KEY", "test-anon-key")

from app.main import app  # noqa: E402
from app.tools.cashflow_runway import build_cashflow_runway, normalize_concept  # noqa: E402


def _sample_movements() -> pd.DataFrame:
    rows = [
        # Alquiler el día 5 en sep, oct, nov y YA cobrado el 3 de dic (no debe volver a cobrarse en dic)
        {"date": "2026-09-05", "type": "expense", "category": "Hogar", "description": "RECIBO ALQUILER", "amount": 800.0, "excluded": False, "duplicate_of": None},
        {"date": "2026-10-05", "type": "expense", "category": "Hogar", "description": "RECIBO ALQUILER", "amount": 800.0, "excluded": False, "duplicate_of": None},
        {"date": "2026-11-05", "type": "expense", "category": "Hogar", "description": "RECIBO ALQUILER", "amount": 800.0, "excluded": False, "duplicate_of": None},
        {"date": "2026-12-02", "type": "expense", "category": "Hogar", "description": "RECIBO ALQUILER", "amount": 800.0, "excluded": False, "duplicate_of": None},
        # Gimnasio el día 12 (aún pendiente en diciembre)
        {"date": "2026-09-12", "type": "expense", "category": "Gimnasio", "description": "GYM CLUB ES12345678901234567890", "amount": 45.0, "excluded": False, "duplicate_of": None},
        {"date": "2026-10-12", "type": "expense", "category": "Gimnasio", "description": "GYM CLUB ES12345678901234567890", "amount": 45.0, "excluded": False, "duplicate_of": None},
        {"date": "2026-11-12", "type": "expense", "category": "Gimnasio", "description": "GYM CLUB ES12345678901234567890", "amount": 45.0, "excluded": False, "duplicate_of": None},
        # Falso positivo desactivado por override
        {"date": "2026-09-18", "type": "expense", "category": "Suscripciones", "description": "PROMO ANUAL", "amount": 20.0, "excluded": False, "duplicate_of": None},
        {"date": "2026-10-18", "type": "expense", "category": "Suscripciones", "description": "PROMO ANUAL", "amount": 20.0, "excluded": False, "duplicate_of": None},
        {"date": "2026-11-18", "type": "expense", "category": "Suscripciones", "description": "PROMO ANUAL", "amount": 20.0, "excluded": False, "duplicate_of": None},
        # Gasto variable cotidiano en meses cerrados (300€/mes -> 10€/día)
        {"date": "2026-09-20", "type": "expense", "category": "Comida", "description": "MERCADONA COMPRA", "amount": 300.0, "excluded": False, "duplicate_of": None},
        {"date": "2026-10-21", "type": "expense", "category": "Comida", "description": "CARREFOUR", "amount": 300.0, "excluded": False, "duplicate_of": None},
        {"date": "2026-11-22", "type": "expense", "category": "Comida", "description": "LIDL SUPERMERCADO", "amount": 300.0, "excluded": False, "duplicate_of": None},
        # Nómina el día 28 con nombre de mes variable
        {"date": "2026-09-28", "type": "income", "category": "Salario", "description": "TRANSFERENCIA NOMINA SEPTIEMBRE", "amount": 2500.0, "excluded": False, "duplicate_of": None},
        {"date": "2026-10-28", "type": "income", "category": "Salario", "description": "TRANSFERENCIA NOMINA OCTUBRE", "amount": 2500.0, "excluded": False, "duplicate_of": None},
        {"date": "2026-11-28", "type": "income", "category": "Salario", "description": "TRANSFERENCIA NOMINA NOVIEMBRE", "amount": 2500.0, "excluded": False, "duplicate_of": None},
    ]
    return pd.DataFrame(rows)


def _sample_cash() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"name": "Cuenta Nómina", "balance": 1200.0, "cash_role": "liquidity"},
            {"name": "Fondo Emergencia", "balance": 9000.0, "cash_role": "emergency"},
            {"name": "Cuenta Compartida", "balance": 400.0, "cash_role": "excluded"},
        ]
    )


def test_normalize_concept_matches_frontend_rules():
    assert normalize_concept("  Netflix.com #1234  ") == "NETFLIX COM"
    assert normalize_concept("Recibo Luz Ibérica") == "RECIBO LUZ IBÉRICA"


def test_runway_isolates_liquidity_skips_settled_and_detects_pre_payroll_valley():
    overrides = [
        {"concept": "PROMO ANUAL", "display_name": None, "monthly_amount": None, "active": False},
        {"concept": "GYM CLUB ES", "display_name": "Gimnasio Municipal", "monthly_amount": 50.0, "active": True},
    ]
    plans = [
        {
            "id": "plan-1",
            "name": "MSCI World",
            "asset_name": "IWDA",
            "rule_type": "fixed",
            "amount": 600.0,
            "frequency": "monthly",
            "start_date": "2026-01-10",
            "annual_multiplier": 1.0,
            "active": True,
        }
    ]

    res = build_cashflow_runway(
        _sample_movements(),
        _sample_cash(),
        plans=plans,
        plan_contributions=[],
        recurring_overrides=overrides,
        horizon_days=45,
        safety_buffer_eur=500.0,
        today=date(2026, 12, 3),
    )

    # 1. Liquidez operativa aislada de Emergencia y Excluidas
    assert res["cashBuckets"]["operationalLiquidityEur"] == 1200.0
    assert res["cashBuckets"]["emergencyCushionEur"] == 9000.0
    assert res["cashBuckets"]["excludedCashEur"] == 400.0

    # 2. Alquiler de diciembre ya se pagó el 2026-12-02: solo aparece el 2027-01-05
    rent_events = [e for e in res["events"] if "ALQUILER" in e["label"].upper()]
    assert [e["date"] for e in rent_events] == ["2027-01-05"]

    # 3. PROMO ANUAL ocultada por override; IBAN eliminado de la descripción del gimnasio
    labels = [e["label"] for e in res["events"]]
    assert not any("PROMO" in lbl.upper() for lbl in labels)
    assert not any("ES1234567890" in lbl for lbl in labels)

    # 4. Nómina detectada el 2026-12-28 pese a cambiar el mes en el concepto
    income_events = [e for e in res["events"] if e["kind"] == "income"]
    assert [e["date"] for e in income_events] == ["2026-12-28"]
    assert income_events[0]["amountEur"] == 2500.0

    # 5. Antes de la nómina del 28-dic:
    #    PROMO ANUAL (20€) desactivada como fijo pasa a gasto variable histórico (300+20=320€/mes -> 10.67€/día)
    #    1200 - 600 (DCA día 10) - 50 (Gym día 12) - 10.67€/día * 24d (256.08€) = 293.92€ (< buffer 500€ -> tight)
    assert res["summary"]["status"] == "tight"
    assert res["summary"]["minProjectedDate"] == "2026-12-27"
    assert res["summary"]["minProjectedBalanceEur"] == 293.92
    assert res["summary"]["maxSafeExtraDcaTodayEur"] == 0.0
    assert len(res["dailySeries"]) == 46


def test_runway_flags_dca_induced_deficit_and_computes_safe_extra_dca():
    cash = pd.DataFrame([{"name": "Operativa", "balance": 2000.0, "cash_role": "liquidity"}])
    base = build_cashflow_runway(
        _sample_movements(),
        cash,
        plans=[],
        horizon_days=45,
        safety_buffer_eur=500.0,
        today=date(2026, 12, 3),
    )
    assert base["summary"]["status"] == "healthy"
    expected_safe = round(base["summary"]["minProjectedBalanceEur"] - 500.0, 2)
    assert base["summary"]["maxSafeExtraDcaTodayEur"] == expected_safe

    # maxSafeExtraDcaTodayEur permanece invariante al simular extra_planned_outflow_eur
    sim = build_cashflow_runway(
        _sample_movements(),
        cash,
        plans=[],
        horizon_days=45,
        safety_buffer_eur=500.0,
        extra_planned_outflow_eur=2500.0,
        today=date(2026, 12, 3),
    )
    assert sim["summary"]["status"] == "deficit"
    assert sim["summary"]["maxSafeExtraDcaTodayEur"] == expected_safe
    assert any("descubierto se evita" in a for a in sim["alerts"])


@patch("app.routers.portfolio.cr.load_recurring_overrides", return_value=[])
@patch("app.routers.portfolio.cr.load_plan_contributions_recent", return_value=[])
@patch("app.routers.portfolio.pw.load_plans", return_value=[])
@patch("app.routers.portfolio.load_table")
@patch("app.routers.portfolio.get_supabase_client")
@patch("app.routers.portfolio._authenticated_user_id", return_value="user-123")
def test_cashflow_runway_http_endpoint(
    _mock_auth,
    mock_sb,
    mock_load_table,
    _mock_plans,
    _mock_contribs,
    _mock_overrides,
):
    mock_sb.return_value = MagicMock()
    mock_load_table.side_effect = [_sample_movements(), _sample_cash()]

    client = TestClient(app)
    resp = client.get(
        "/api/portfolio/cashflow-runway?horizon_days=30&safety_buffer_eur=600",
        headers={"Authorization": "Bearer valid-jwt"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["horizonDays"] == 30
    assert body["summary"]["safetyBufferEur"] == 600.0
    assert len(body["dailySeries"]) == 31
