import json
import stat

import pandas as pd
import pytest

from app import mcp_server


@pytest.fixture
def frames():
    movements = pd.DataFrame(
        [
            {"date": "2026-06-01", "type": "expense", "category": "Comida", "amount": 100.0,
             "description": "SUPER", "currency": "EUR"},
            {"date": "2026-06-10", "type": "income", "category": "Nómina", "amount": 2000.0,
             "description": "NOMINA", "currency": "EUR"},
        ]
    ).assign(date=lambda d: pd.to_datetime(d["date"]))
    portfolio = pd.DataFrame(
        [{"asset_name": "MSCI World", "ticker": "IWDA", "quantity": 10.0,
          "current_price": 100.0, "avg_cost": 80.0}]
    )
    return movements, portfolio


@pytest.fixture
def server(monkeypatch, tmp_path, frames):
    movements, portfolio = frames
    calls = []

    def loader():
        calls.append(1)
        return movements, portfolio

    monkeypatch.setattr(mcp_server, "_load_frames", loader)
    monkeypatch.setattr(mcp_server, "_load_cash", lambda: pd.DataFrame())
    monkeypatch.setattr(mcp_server, "AUDIT_PATH", tmp_path / "state" / "audit.log")
    mcp_server.reset_cache()
    yield type("Fixture", (), {"loader_calls": calls, "audit": tmp_path / "state" / "audit.log"})
    mcp_server.reset_cache()


# --- Caché -------------------------------------------------------------------------


def test_loads_the_data_once_within_the_ttl(server):
    mcp_server.get_frames(now=lambda: 0.0)
    mcp_server.get_frames(now=lambda: mcp_server.CACHE_TTL_SECONDS - 1)

    assert len(server.loader_calls) == 1


def test_reloads_the_data_after_the_ttl(server):
    mcp_server.get_frames(now=lambda: 0.0)
    mcp_server.get_frames(now=lambda: mcp_server.CACHE_TTL_SECONDS + 1)

    assert len(server.loader_calls) == 2


def test_recent_frame_keeps_the_last_180_days(server):
    _, recent, _ = mcp_server.get_frames(now=lambda: 0.0)

    assert len(recent) == 2


def test_recent_frame_drops_older_movements(monkeypatch, server):
    old = pd.DataFrame(
        [
            {"date": "2025-01-01", "type": "expense", "category": "Viejo", "amount": 5.0,
             "description": "", "currency": "EUR"},
            {"date": "2026-06-01", "type": "expense", "category": "Comida", "amount": 10.0,
             "description": "", "currency": "EUR"},
        ]
    ).assign(date=lambda d: pd.to_datetime(d["date"]))
    monkeypatch.setattr(mcp_server, "_load_frames", lambda: (old, pd.DataFrame()))
    mcp_server.reset_cache()

    full, recent, _ = mcp_server.get_frames(now=lambda: 0.0)

    assert len(full) == 2
    assert list(recent["category"]) == ["Comida"]


# --- Auditoría ---------------------------------------------------------------------


def test_audit_writes_one_json_line_per_call(server):
    mcp_server.audit("get_month_spend", {"month": "2026-06"}, rows=1)
    mcp_server.audit("get_portfolio_summary", {}, rows=3)

    lines = server.audit.read_text().strip().splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    assert first["tool"] == "get_month_spend"
    assert first["args"] == {"month": "2026-06"}
    assert first["rows"] == 1
    assert "timestamp" in first


def test_audit_file_is_not_readable_by_other_users(server):
    mcp_server.audit("get_month_spend", {}, rows=1)

    assert stat.S_IMODE(server.audit.stat().st_mode) & 0o077 == 0


def test_audit_does_not_record_amounts_or_descriptions(server):
    mcp_server.audit("list_movements", {"start_date": "2026-06-01", "limit": 50}, rows=2)

    logged = json.loads(server.audit.read_text().strip())
    assert logged["args"] == {"start_date": "2026-06-01", "limit": 50}
    assert "SUPER" not in server.audit.read_text()


def test_audit_never_breaks_a_tool_call(monkeypatch, server):
    monkeypatch.setattr(mcp_server, "AUDIT_PATH", server.audit.parent / "no-se-puede" / "x" / "audit.log")
    monkeypatch.setattr(mcp_server.Path, "mkdir", lambda *a, **k: (_ for _ in ()).throw(OSError("disco lleno")))

    mcp_server.audit("get_month_spend", {}, rows=1)  # no debe lanzar


# --- Herramientas ------------------------------------------------------------------


def test_month_spend_matches_the_underlying_function(server):
    result = mcp_server.get_month_spend("2026-06")

    assert result["totalSpend"] == 100.0
    assert result["transactionCount"] == 1


def test_list_movements_applies_the_sanitizer_and_the_whitelist(server):
    result = mcp_server.list_movements("2026-06-01", "2026-06-30")

    assert set(result["movements"][0]) == {
        "date", "amount", "currency", "type", "category", "description_untrusted"
    }


def test_net_worth_uses_the_recent_window(server):
    result = mcp_server.get_net_worth_summary()

    assert result["portfolioValue"] == 1000.0
    assert result["netSavingsPeriod"] == 1900.0


def test_net_worth_and_cash_use_the_bank_balances(monkeypatch, server):
    cash = pd.DataFrame([{"name": "BBVA", "balance": 250.0, "bank_account_uid": "u",
                          "balance_synced_at": "2026-11-20T08:00:00+00:00", "updated_at": None}])
    monkeypatch.setattr(mcp_server, "_load_cash", lambda: cash)
    mcp_server.reset_cache()

    assert mcp_server.get_net_worth_summary()["totalNetWorth"] == 1250.0
    assert mcp_server.get_cash_summary()["totalCash"] == 250.0


def test_category_trend_uses_the_full_history(monkeypatch, server):
    long_history = pd.DataFrame(
        [{"date": f"2026-{month:02d}-01", "type": "expense", "category": "Comida", "amount": 10.0,
          "description": "", "currency": "EUR"} for month in range(1, 9)]
    ).assign(date=lambda d: pd.to_datetime(d["date"]))
    monkeypatch.setattr(mcp_server, "_load_frames", lambda: (long_history, pd.DataFrame()))
    mcp_server.reset_cache()

    result = mcp_server.get_category_trend("Comida", months=8)

    assert len(result["trend"]) == 8


def test_every_tool_call_is_audited(server):
    mcp_server.get_month_spend("2026-06")
    mcp_server.list_movements("2026-06-01", "2026-06-30")

    tools = [json.loads(line)["tool"] for line in server.audit.read_text().strip().splitlines()]
    assert tools == ["get_month_spend", "list_movements"]


def test_tools_report_errors_instead_of_crashing(monkeypatch, server):
    monkeypatch.setattr(mcp_server, "_load_frames", lambda: (_ for _ in ()).throw(RuntimeError("supabase caído")))
    mcp_server.reset_cache()

    result = mcp_server.get_month_spend()

    assert "error" in result
    assert "supabase caído" in result["error"]


# --- Mes en curso ------------------------------------------------------------------


@pytest.fixture
def mid_june(monkeypatch):
    """Hoy es el 6 de junio de 2026: el mes de los datos de prueba, a medias."""
    import datetime as dt

    monkeypatch.setattr(mcp_server, "_today", lambda: dt.date(2026, 6, 6))


def test_month_spend_flags_the_current_month_as_partial(server, mid_june):
    result = mcp_server.get_month_spend("2026-06")

    assert result["partialMonth"] is True
    assert result["daysElapsed"] == 6
    assert result["daysInMonth"] == 30


def test_month_spend_does_not_flag_a_finished_month(server, monkeypatch):
    import datetime as dt

    monkeypatch.setattr(mcp_server, "_today", lambda: dt.date(2026, 8, 1))

    result = mcp_server.get_month_spend("2026-06")

    assert result["partialMonth"] is False
    assert "daysElapsed" not in result


def test_savings_summary_warns_when_the_month_is_partial(server, mid_june):
    result = mcp_server.get_savings_summary("2026-06")

    assert result["partialMonth"] is True
    assert "incompleto" in result["note"]


def test_month_comparison_warns_about_comparing_a_partial_month(server, mid_june, monkeypatch):
    two_months = pd.DataFrame(
        [
            {"date": "2026-05-15", "type": "expense", "category": "Comida", "amount": 500.0,
             "description": "", "currency": "EUR"},
            {"date": "2026-06-01", "type": "expense", "category": "Comida", "amount": 100.0,
             "description": "", "currency": "EUR"},
        ]
    ).assign(date=lambda d: pd.to_datetime(d["date"]))
    monkeypatch.setattr(mcp_server, "_load_frames", lambda: (two_months, pd.DataFrame()))
    mcp_server.reset_cache()

    result = mcp_server.get_month_comparison("2026-06", "2026-05")

    assert result["partialMonth"] is True
    assert "6 de 30" in result["note"]


def test_partial_month_annotation_leaves_errors_untouched(server, mid_june):
    result = mcp_server.get_month_spend("2026-01")

    assert "error" in result
    assert "partialMonth" not in result


def test_default_month_is_also_annotated(server, mid_june):
    result = mcp_server.get_month_spend()

    assert result["month"] == "2026-06"
    assert result["partialMonth"] is True


def test_server_instructions_tell_the_model_what_to_do_with_partial_months():
    assert "partialMonth" in mcp_server.server.instructions


WRITE_TOOLS = {"create_position", "add_purchase", "update_position", "delete_position",
               "update_lot", "delete_lot", "replace_lots", "record_plan_contribution",
               "upsert_watchlist_item", "remove_watchlist_item"}


def test_only_the_portfolio_write_tools_are_not_read_only():
    tools = mcp_server.server._tool_manager.list_tools()
    read_tools = [t for t in tools if t.name not in WRITE_TOOLS]
    write_tools = [t for t in tools if t.name in WRITE_TOOLS]

    assert read_tools and all(t.annotations.read_only_hint for t in read_tools)
    assert len(write_tools) == 10 and not any(t.annotations.read_only_hint for t in write_tools)
    assert next(t for t in write_tools if t.name == "delete_position").annotations.destructive_hint


def _config(allow):
    return type("C", (), {"allow_portfolio_writes": allow, "owner_user_id": "owner"})()


def test_write_tools_refuse_when_the_local_switch_is_off(monkeypatch, server):
    monkeypatch.setattr(mcp_server, "load_config", lambda: _config(False))
    called = []
    monkeypatch.setattr(mcp_server.pw, "add_purchase", lambda *a, **k: called.append(1))

    result = mcp_server.add_purchase(position="IWDA", date="2026-11-20", quantity=1, price=1)

    assert "desactivada" in result["error"] and called == []


def test_confirmed_write_is_audited_without_amounts_and_clears_the_cache(monkeypatch, server):
    monkeypatch.setattr(mcp_server, "load_config", lambda: _config(True))
    monkeypatch.setattr(mcp_server, "get_reader_client", lambda config=None: object())
    monkeypatch.setattr(mcp_server.pw, "add_purchase", lambda *a, **k: {"applied": True})
    mcp_server.get_frames()

    mcp_server.add_purchase(position="IWDA", date="2026-11-20", quantity=3, price=123.45, confirm=True)

    line = json.loads(server.audit.read_text().splitlines()[-1])
    assert line["tool"] == "add_purchase"
    assert line["args"] == {"position": "IWDA", "confirm": True, "applied": True}
    assert "123.45" not in server.audit.read_text()
    assert mcp_server._cache is None


def test_registers_the_expected_tools():
    names = {tool.name for tool in mcp_server.server._tool_manager.list_tools()}

    assert names == {
        "get_month_spend",
        "get_top_categories",
        "get_month_comparison",
        "get_category_trend",
        "get_savings_summary",
        "get_net_worth_summary",
        "get_portfolio_summary",
        "get_cash_summary",
        "list_movements",
        "list_lots",
        "get_plans_status",
        "get_watchlist",
        "get_portfolio_radar",
        "get_rebalance_proposal",
        "get_cashflow_runway",
    } | WRITE_TOOLS


def test_plans_status_falls_back_to_the_base_quota_when_routine_summary_fails(monkeypatch, server):
    class Client:
        class auth:
            @staticmethod
            def get_session():
                raise RuntimeError("sin sesión")

    monkeypatch.setattr(mcp_server, "load_config", lambda: type("C", (), {
        "owner_user_id": "owner", "supabase_url": "https://x", "supabase_anon_key": "k"})())
    monkeypatch.setattr(mcp_server, "get_reader_client", lambda config=None: Client())
    monkeypatch.setattr(mcp_server.pw, "load_plans", lambda c, o: [
        {"id": "a", "name": "Oro", "asset_name": "Gold", "amount": 100, "active": True,
         "asset_class": "gold", "start_date": "2026-06-01", "frequency": "monthly"}])
    monkeypatch.setattr(mcp_server.pw, "load_contributions", lambda c, o, m: [])

    result = mcp_server.get_plans_status("2026-11")

    assert result["pending"] == ["Oro"] and result["plans"][0]["plannedEur"] == 100.0
    assert "cuota base" in result["note"]


def test_plan_contribution_audit_names_the_plan_not_the_amount(monkeypatch, server):
    monkeypatch.setattr(mcp_server, "load_config", lambda: _config(True))
    monkeypatch.setattr(mcp_server, "get_reader_client", lambda config=None: object())
    monkeypatch.setattr(mcp_server.pw, "load_plans", lambda c, o: [])
    monkeypatch.setattr(mcp_server.pw, "record_plan_contribution", lambda *a, **k: {"applied": False})

    mcp_server.record_plan_contribution(plan="Oro", month="2026-11", amount=987.65, price=70)

    line = json.loads(server.audit.read_text().splitlines()[-1])
    assert line["args"]["position"] == "Oro" and "987.65" not in server.audit.read_text()
