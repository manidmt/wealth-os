import pandas as pd
import pytest

from app.tools import portfolio_writes as pw


def _portfolio():
    return pd.DataFrame([
        {"id": "p1", "asset_name": "MSCI World", "ticker": "IWDA", "isin": "IE00B4L5Y983"},
        {"id": "p2", "asset_name": "Bitcoin", "ticker": "BTC", "isin": None},
        {"id": "p3", "asset_name": "Fondo Indexado", "ticker": None, "isin": "ES0000000001"},
    ])


class FakeClient:
    def __init__(self, applied=False):
        self.calls = []
        self.applied = applied

    def rpc(self, name, params):
        self.calls.append((name, params))
        client = self

        class Q:
            def execute(self_inner):
                return type("R", (), {"data": {"applied": params.get("p_confirm", False) and client.applied or params.get("p_confirm", False),
                                               "before": {}, "after": {}}})()
        return Q()


@pytest.mark.parametrize("ref,expected", [
    ("p2", "p2"), ("iwda", "p1"), ("ie00b4l5y983", "p1"), ("fondo indexado", "p3"), ("  BTC ", "p2"),
])
def test_resolves_a_position_by_id_ticker_isin_or_name(ref, expected):
    assert pw.resolve_position(_portfolio(), ref) == expected


def test_unknown_position_lists_the_options():
    with pytest.raises(pw.PositionNotFound, match="MSCI World \\(IWDA\\)"):
        pw.resolve_position(_portfolio(), "Apple")


def test_ambiguous_position_is_rejected():
    df = pd.concat([_portfolio(), pd.DataFrame([{"id": "p4", "asset_name": "Otro", "ticker": "BTC", "isin": None}])])
    with pytest.raises(pw.PositionNotFound, match="varias"):
        pw.resolve_position(df, "BTC")


def test_add_purchase_previews_by_default_and_sends_the_resolved_id():
    client = FakeClient()
    result = pw.add_purchase(client, "owner", _portfolio(), position="IWDA", date="2026-11-20", quantity=2, price=100.5)

    name, params = client.calls[0]
    assert name == "mcp_add_purchase"
    assert params["p_position_id"] == "p1" and params["p_owner"] == "owner"
    assert params["p_confirm"] is False
    assert result["applied"] is False and "confirm=true" in result["note"]


def test_confirmed_change_has_no_preview_note():
    client = FakeClient(applied=True)
    result = pw.add_purchase(client, "owner", _portfolio(), position="IWDA", date="2026-11-20",
                             quantity=2, price=100, confirm=True)

    assert client.calls[0][1]["p_confirm"] is True
    assert result["applied"] is True and "note" not in result


def test_update_rejects_fields_that_are_not_editable_before_calling_the_db():
    client = FakeClient()
    with pytest.raises(ValueError, match="user_id"):
        pw.update_position(client, "owner", _portfolio(), position="BTC", changes={"user_id": "x"})
    assert client.calls == []


def test_update_rejects_unknown_asset_types():
    with pytest.raises(ValueError, match="asset_type"):
        pw.update_position(FakeClient(), "owner", _portfolio(), position="BTC", changes={"asset_type": "nft"})


def test_create_position_validates_the_asset_type():
    with pytest.raises(ValueError, match="asset_type"):
        pw.create_position(FakeClient(), "owner", asset_name="X", asset_type="house")


def test_delete_previews_unless_confirmed():
    client = FakeClient()
    pw.delete_position(client, "owner", _portfolio(), position="Bitcoin")
    assert client.calls[0] == ("mcp_delete_position", {"p_owner": "owner", "p_position_id": "p2", "p_confirm": False})


def test_replace_lots_validates_every_lot_before_calling_the_db():
    client = FakeClient()
    with pytest.raises(ValueError, match="price"):
        pw.replace_lots(client, "owner", _portfolio(), position="BTC",
                        lots=[{"date": "2026-01-01", "quantity": 1, "price": 10},
                              {"date": "2026-02-01", "quantity": 1}])
    with pytest.raises(ValueError, match="user_id"):
        pw.replace_lots(client, "owner", _portfolio(), position="BTC",
                        lots=[{"date": "2026-01-01", "quantity": 1, "price": 10, "user_id": "x"}])
    with pytest.raises(ValueError, match="mayor que 0"):
        pw.replace_lots(client, "owner", _portfolio(), position="BTC",
                        lots=[{"date": "2026-01-01", "quantity": 0, "price": 10}])
    assert client.calls == []


def test_replace_lots_sends_numbers_and_the_resolved_position():
    client = FakeClient()
    pw.replace_lots(client, "owner", _portfolio(), position="Bitcoin",
                    lots=[{"date": "2026-01-01", "quantity": "0.5", "price": 2000}])
    name, params = client.calls[0]
    assert name == "mcp_replace_lots" and params["p_position_id"] == "p2"
    assert params["p_lots"] == [{"date": "2026-01-01", "quantity": 0.5, "price": 2000.0}]


def test_update_lot_rejects_non_lot_fields():
    with pytest.raises(ValueError, match="position_id"):
        pw.update_lot(FakeClient(), "owner", lot_id="l1", changes={"position_id": "p9"})


# ─── Planes ───────────────────────────────────────────────────────────────────

PLANS = [
    {"id": "g", "name": "Oro (IGLN)", "asset_name": "iShares Physical Gold", "amount": 100, "active": True,
     "asset_class": "gold", "start_date": "2026-06-01", "frequency": "monthly", "portfolio_position_id": None},
    {"id": "w", "name": "RV Core (MSCI World)", "asset_name": "MSCI World (IWDA)", "amount": 200, "active": True,
     "asset_class": "rv_core", "start_date": "2026-06-01", "frequency": "monthly", "portfolio_position_id": "p1"},
    {"id": "f", "name": "Fondo de Pensiones", "asset_name": "Fondo", "amount": 125, "active": True,
     "asset_class": None, "start_date": "2026-12-01", "frequency": "monthly", "portfolio_position_id": "p3"},
    {"id": "x", "name": "Viejo", "asset_name": "X", "amount": 10, "active": False,
     "asset_class": None, "start_date": "2026-01-01", "frequency": "monthly", "portfolio_position_id": None},
]


@pytest.mark.parametrize("ref,expected", [("g", "g"), ("oro (igln)", "g"), ("MSCI World (IWDA)", "w")])
def test_resolves_a_plan_by_id_name_or_asset(ref, expected):
    assert pw.resolve_plan(PLANS, ref)["id"] == expected


def test_unknown_plan_lists_the_options():
    with pytest.raises(pw.PlanNotFound, match="Oro \\(IGLN\\)"):
        pw.resolve_plan(PLANS, "Apple")


def test_plans_status_marks_pending_and_recorded_and_skips_inactive_or_future_plans():
    contributions = [{"plan_id": "w", "date": "2026-11-01", "actual_amount": "200", "price": "100", "units": "2"}]

    result = pw.plans_status(PLANS, contributions, _portfolio(), "2026-11", {"g": 150.0, "w": 200.0})

    assert [r["plan"] for r in result["plans"]] == ["Oro (IGLN)", "RV Core (MSCI World)"]
    assert result["pending"] == ["Oro (IGLN)"]
    gold, world = result["plans"]
    assert gold["plannedEur"] == 150.0 and gold["baseEur"] == 100.0 and gold["position"] is None
    assert world["status"] == "registrada" and world["recorded"]["units"] == 2.0
    assert world["position"] == "MSCI World"
    assert "note" not in result


def test_record_contribution_previews_and_resolves_plan_and_position():
    client = FakeClient()

    result = pw.record_plan_contribution(client, "owner", PLANS, _portfolio(), plan="oro (igln)",
                                         month="2026-09", amount=100, price=70.5, position="IWDA")

    name, params = client.calls[0]
    assert name == "mcp_record_plan_contribution"
    assert params["p_plan_id"] == "g" and params["p_position_id"] == "p1"
    assert params["p_add_lot"] is True and params["p_confirm"] is False
    assert result["applied"] is False and "note" in result


def test_record_contribution_rejects_bad_amounts_before_calling_the_db():
    client = FakeClient()
    with pytest.raises(ValueError):
        pw.record_plan_contribution(client, "owner", PLANS, _portfolio(), plan="g", month="2026-09", amount=0)
    with pytest.raises(ValueError):
        pw.record_plan_contribution(client, "owner", PLANS, _portfolio(), plan="g", month="2026-09",
                                    amount=10, price=-1)
    assert client.calls == []
