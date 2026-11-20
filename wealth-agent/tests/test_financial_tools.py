import json

import pandas as pd

from app.tools.financial_tools import dispatch_tool


def _movements():
    return pd.DataFrame(
        [
            {"date": "2026-06-01", "type": "expense", "category": "Comida", "amount": 100.0},
            {"date": "2026-06-05", "type": "expense", "category": "Ocio", "amount": 50.0},
            {"date": "2026-06-10", "type": "income", "category": "Nómina", "amount": 2000.0},
        ]
    ).assign(date=lambda d: pd.to_datetime(d["date"]))


def _empty_portfolio():
    return pd.DataFrame(columns=["asset_name", "ticker", "quantity", "current_price", "avg_cost"])


def test_dispatch_tool_routes_to_get_month_spend():
    result = json.loads(dispatch_tool("get_month_spend", {}, _movements(), _empty_portfolio()))

    assert result["month"] == "2026-06"
    assert result["totalSpend"] == 150.0
    assert result["transactionCount"] == 2


def test_dispatch_tool_forwards_args_to_get_top_categories():
    result = json.loads(
        dispatch_tool("get_top_categories", {"limit": 1}, _movements(), _empty_portfolio())
    )

    assert len(result["categories"]) == 1
    assert result["categories"][0]["name"] == "Comida"


def test_dispatch_tool_unknown_tool_returns_error():
    result = json.loads(dispatch_tool("does_not_exist", {}, _movements(), _empty_portfolio()))

    assert "error" in result


# --- Efectivo y patrimonio ------------------------------------------------------------

from app.tools.financial_tools import get_cash_summary, get_net_worth_summary  # noqa: E402


def _portfolio():
    return pd.DataFrame(
        [{"asset_name": "MSCI World", "ticker": "IWDA", "quantity": 10.0,
          "current_price": 100.0, "avg_cost": 80.0, "fx_to_eur": None}]
    )


def _cash():
    return pd.DataFrame(
        [
            {"name": "BBVA", "balance": 1000.0, "bank_account_uid": "uid-1",
             "balance_synced_at": "2026-11-20T08:01:00+00:00", "updated_at": "2026-11-20T08:01:00+00:00"},
            {"name": "Hucha", "balance": 500.0, "bank_account_uid": None,
             "balance_synced_at": None, "updated_at": "2026-10-01T10:00:00+00:00"},
            {"name": "Trade Republic", "balance": 8500.0, "bank_account_uid": "uid-2",
             "balance_synced_at": "2026-11-20T08:01:10+00:00", "updated_at": "2026-11-20T08:01:10+00:00"},
        ]
    )


def test_cash_summary_lists_accounts_by_balance_with_their_source():
    result = get_cash_summary(_cash(), _portfolio())

    assert [a["name"] for a in result["accounts"]] == ["Trade Republic", "BBVA", "Hucha"]
    assert result["accounts"][0] == {
        "name": "Trade Republic", "balance": 8500.0, "source": "banco",
        "updatedAt": "2026-11-20T08:01:10+00:00",
    }
    assert result["accounts"][2]["source"] == "manual"
    assert result["accounts"][2]["updatedAt"] == "2026-10-01T10:00:00+00:00"


def test_cash_summary_splits_net_worth_between_cash_and_investments():
    result = get_cash_summary(_cash(), _portfolio())

    assert result["totalCash"] == 10000.0
    assert result["portfolioValue"] == 1000.0
    assert result["totalNetWorth"] == 11000.0
    assert result["cashPct"] == 90.91
    assert result["investedPct"] == 9.09


def test_cash_summary_without_accounts_says_so():
    result = get_cash_summary(pd.DataFrame(), _portfolio())

    assert result["accounts"] == []
    assert "no tiene cuentas de efectivo" in result["note"]


def test_net_worth_uses_real_balances_when_there_are_cash_accounts():
    result = get_net_worth_summary(_movements(), _portfolio(), _cash())

    assert result["cashBalance"] == 10000.0
    assert result["totalNetWorth"] == 11000.0
    assert "saldos" in result["methodology"]


def test_net_worth_falls_back_to_recent_savings_without_cash_accounts():
    result = get_net_worth_summary(_movements(), _portfolio(), pd.DataFrame())

    assert "cashBalance" not in result
    assert result["totalNetWorth"] == 1000.0 + 1850.0
