"""Escritura de cartera desde el MCP.

El MCP no escribe en las tablas: llama a funciones de la base de datos
(mcp_create_position, mcp_add_purchase, mcp_update_position, mcp_delete_position)
que comprueban el permiso data_readers.can_write_portfolio, validan los datos y
registran cada cambio en portfolio_change_log. Ver la migración
20261123120000_mcp_portfolio_writes.sql.

Todas funcionan en dos pasos: sin confirm devuelven una vista previa (antes y
después) sin cambiar nada; con confirm=True aplican el cambio.
"""

import pandas as pd

ASSET_TYPES = ("etf", "stock", "crypto", "fund", "bond", "broker_cash", "other")

EDITABLE_FIELDS = (
    "asset_name", "ticker", "isin", "asset_type", "platform", "currency",
    "current_price", "notes", "quantity", "avg_cost",
)

PREVIEW_NOTE = (
    "Vista previa: no se ha cambiado nada. Enséñale al usuario el antes y el después "
    "y, solo si lo aprueba explícitamente, repite la llamada con confirm=true."
)


class PositionNotFound(ValueError):
    pass


def resolve_position(portfolio: pd.DataFrame, ref: str) -> str:
    """Id de la posición a partir de su id, ticker, ISIN o nombre exacto.

    Si no hay ninguna o hay varias, error con las opciones para que el modelo
    pueda preguntar en vez de adivinar.
    """
    ref = (ref or "").strip()
    if not ref:
        raise PositionNotFound("Indica la posición (ticker, ISIN, nombre o id)")
    if portfolio is None or portfolio.empty:
        raise PositionNotFound("La cartera está vacía")

    def column(name):
        return portfolio[name].fillna("").astype(str).str.strip() if name in portfolio.columns else None

    for name, normalize in (("id", str), ("ticker", str.upper), ("isin", str.upper), ("asset_name", str.lower)):
        values = column(name)
        if values is None:
            continue
        target = normalize(ref)
        matches = portfolio[values.map(normalize) == target]
        if len(matches) == 1:
            return str(matches.iloc[0]["id"])
        if len(matches) > 1:
            names = ", ".join(sorted(matches["asset_name"].astype(str)))
            raise PositionNotFound(f"'{ref}' coincide con varias posiciones: {names}. Usa el id o el ISIN")

    available = ", ".join(
        f"{row['asset_name']} ({row['ticker']})" if row.get("ticker") else str(row["asset_name"])
        for _, row in portfolio.iterrows()
    )
    raise PositionNotFound(f"No encuentro la posición '{ref}'. Posiciones: {available}")


def _rpc(client, name: str, params: dict) -> dict:
    result = client.rpc(name, params).execute().data
    if not isinstance(result, dict):
        raise RuntimeError(f"Respuesta inesperada de {name}")
    if not result.get("applied"):
        result["note"] = PREVIEW_NOTE
    return result


def _num(value):
    return None if value is None else float(value)


def create_position(client, owner_id: str, *, asset_name: str, asset_type: str, ticker=None, isin=None,
                    platform=None, currency="EUR", current_price=None, notes=None,
                    purchase_date=None, purchase_quantity=None, purchase_price=None, confirm=False) -> dict:
    if asset_type not in ASSET_TYPES:
        raise ValueError(f"asset_type debe ser uno de: {', '.join(ASSET_TYPES)}")
    return _rpc(client, "mcp_create_position", {
        "p_owner": owner_id,
        "p_asset_name": asset_name,
        "p_asset_type": asset_type,
        "p_ticker": ticker,
        "p_isin": isin,
        "p_platform": platform,
        "p_currency": currency or "EUR",
        "p_current_price": _num(current_price),
        "p_notes": notes,
        "p_purchase_date": purchase_date,
        "p_purchase_quantity": _num(purchase_quantity),
        "p_purchase_price": _num(purchase_price),
        "p_confirm": bool(confirm),
    })


def add_purchase(client, owner_id: str, portfolio: pd.DataFrame, *, position: str, date: str,
                 quantity: float, price: float, notes=None, confirm=False) -> dict:
    return _rpc(client, "mcp_add_purchase", {
        "p_owner": owner_id,
        "p_position_id": resolve_position(portfolio, position),
        "p_date": date,
        "p_quantity": _num(quantity),
        "p_price": _num(price),
        "p_notes": notes,
        "p_confirm": bool(confirm),
    })


def update_position(client, owner_id: str, portfolio: pd.DataFrame, *, position: str, changes: dict,
                    confirm=False) -> dict:
    if not isinstance(changes, dict) or not changes:
        raise ValueError("changes debe ser un objeto con los campos a cambiar")
    unknown = sorted(set(changes) - set(EDITABLE_FIELDS))
    if unknown:
        raise ValueError(f"Campos no editables: {', '.join(unknown)}. Permitidos: {', '.join(EDITABLE_FIELDS)}")
    if "asset_type" in changes and changes["asset_type"] not in ASSET_TYPES:
        raise ValueError(f"asset_type debe ser uno de: {', '.join(ASSET_TYPES)}")
    return _rpc(client, "mcp_update_position", {
        "p_owner": owner_id,
        "p_position_id": resolve_position(portfolio, position),
        "p_changes": changes,
        "p_confirm": bool(confirm),
    })


def delete_position(client, owner_id: str, portfolio: pd.DataFrame, *, position: str, confirm=False) -> dict:
    return _rpc(client, "mcp_delete_position", {
        "p_owner": owner_id,
        "p_position_id": resolve_position(portfolio, position),
        "p_confirm": bool(confirm),
    })


# ─── Lotes de compra ──────────────────────────────────────────────────────────

LOT_FIELDS = ("date", "quantity", "price", "notes")
MAX_LOTS = 50


def list_lots(client, owner_id: str, portfolio: pd.DataFrame, *, position: str) -> dict:
    position_id = resolve_position(portfolio, position)
    rows = (
        client.table("position_lots")
        .select("id, date, quantity, price, notes, plan_contribution_id")
        .eq("user_id", owner_id)
        .eq("position_id", position_id)
        .order("date")
        .execute()
        .data
    ) or []
    name = portfolio.loc[portfolio["id"].astype(str) == position_id, "asset_name"].iloc[0]
    return {
        "position": name,
        "lots": [
            {
                "id": r["id"],
                "date": r["date"],
                "quantity": float(r["quantity"]),
                "price": float(r["price"]),
                "cost": round(float(r["quantity"]) * float(r["price"]), 2),
                "notes": r.get("notes"),
                "fromPlan": r.get("plan_contribution_id") is not None,
            }
            for r in rows
        ],
    }


def _check_lot(lot: dict, *, partial: bool) -> dict:
    if not isinstance(lot, dict) or not lot:
        raise ValueError("Cada lote debe ser un objeto con date, quantity y price")
    unknown = sorted(set(lot) - set(LOT_FIELDS))
    if unknown:
        raise ValueError(f"Campos no válidos en un lote: {', '.join(unknown)}. Permitidos: {', '.join(LOT_FIELDS)}")
    if not partial:
        missing = [k for k in ("date", "quantity", "price") if lot.get(k) in (None, "")]
        if missing:
            raise ValueError(f"Falta {', '.join(missing)} en un lote")
    for key in ("quantity", "price"):
        if key in lot and (lot[key] is None or float(lot[key]) <= 0):
            raise ValueError(f"{key} debe ser mayor que 0")
    return {k: (float(v) if k in ("quantity", "price") else v) for k, v in lot.items()}


def update_lot(client, owner_id: str, *, lot_id: str, changes: dict, confirm=False) -> dict:
    return _rpc(client, "mcp_update_lot", {
        "p_owner": owner_id,
        "p_lot_id": lot_id,
        "p_changes": _check_lot(changes, partial=True),
        "p_confirm": bool(confirm),
    })


def delete_lot(client, owner_id: str, *, lot_id: str, confirm=False) -> dict:
    return _rpc(client, "mcp_delete_lot", {"p_owner": owner_id, "p_lot_id": lot_id, "p_confirm": bool(confirm)})


def replace_lots(client, owner_id: str, portfolio: pd.DataFrame, *, position: str, lots: list,
                 confirm=False) -> dict:
    if not isinstance(lots, list) or not lots:
        raise ValueError("lots debe ser una lista con al menos un lote")
    if len(lots) > MAX_LOTS:
        raise ValueError(f"Como máximo {MAX_LOTS} lotes")
    return _rpc(client, "mcp_replace_lots", {
        "p_owner": owner_id,
        "p_position_id": resolve_position(portfolio, position),
        "p_lots": [_check_lot(lot, partial=False) for lot in lots],
        "p_confirm": bool(confirm),
    })


# ─── Planes de inversión y aportaciones ───────────────────────────────────────

class PlanNotFound(ValueError):
    pass


def resolve_plan(plans: list[dict], ref: str) -> dict:
    """Plan a partir de su id, nombre o activo (sin distinguir mayúsculas).

    Si no hay ninguno o hay varios, error con las opciones, como resolve_position.
    """
    ref = (ref or "").strip()
    if not ref:
        raise PlanNotFound("Indica el plan (nombre, activo o id)")
    for key in ("id", "name", "asset_name"):
        matches = [p for p in plans if str(p.get(key) or "").strip().lower() == ref.lower()]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise PlanNotFound(f"'{ref}' coincide con varios planes: {', '.join(sorted(p['name'] for p in matches))}")
    available = ", ".join(sorted(p["name"] for p in plans)) or "ninguno"
    raise PlanNotFound(f"No encuentro el plan '{ref}'. Planes: {available}")


def load_plans(client, owner_id: str) -> list[dict]:
    return (
        client.table("investment_plans")
        .select("id, name, asset_name, rule_type, amount, frequency, active, asset_class, start_date, "
                "portfolio_position_id")
        .eq("user_id", owner_id)
        .order("name")
        .execute()
        .data
    ) or []


def load_contributions(client, owner_id: str, month: str) -> list[dict]:
    return (
        client.table("plan_contributions")
        .select("plan_id, date, planned_amount, actual_amount, price, units")
        .eq("user_id", owner_id)
        .eq("date", f"{month}-01")
        .execute()
        .data
    ) or []


def plans_status(plans: list[dict], contributions: list[dict], portfolio: pd.DataFrame, month: str,
                 strategy_quotas: dict | None) -> dict:
    """Para cada plan activo del mes: lo previsto y si la aportación ya está registrada.

    strategy_quotas: {plan_id: cuota efectiva €} de los planes con estrategia; None
    si no se pudieron calcular (entonces se usa la cuota base).
    """
    by_plan = {c["plan_id"]: c for c in contributions}
    names = {}
    if portfolio is not None and not portfolio.empty and {"id", "asset_name"} <= set(portfolio.columns):
        names = dict(zip(portfolio["id"].astype(str), portfolio["asset_name"].astype(str)))
    rows, pending = [], []
    for p in plans:
        if not p.get("active") or str(p.get("start_date") or "")[:7] > month:
            continue
        base = None if p.get("amount") is None else float(p["amount"])
        planned = base
        if p.get("asset_class") and strategy_quotas and p["id"] in strategy_quotas:
            planned = strategy_quotas[p["id"]]
        c = by_plan.get(p["id"])
        row = {
            "plan": p["name"],
            "asset": p["asset_name"],
            "frequency": p.get("frequency"),
            "plannedEur": planned,
            "baseEur": base,
            "position": names.get(str(p.get("portfolio_position_id"))) if p.get("portfolio_position_id") else None,
            "status": "registrada" if c else "pendiente",
        }
        if c:
            row["recorded"] = {
                "amountEur": None if c.get("actual_amount") is None else float(c["actual_amount"]),
                "price": None if c.get("price") is None else float(c["price"]),
                "units": None if c.get("units") is None else float(c["units"]),
            }
        else:
            pending.append(p["name"])
        rows.append(row)
    result = {"month": month, "plans": rows, "pending": pending}
    if strategy_quotas is None and any(p.get("asset_class") for p in plans):
        result["note"] = "No se pudo calcular la cuota de estrategia: plannedEur es la cuota base."
    return result


def record_plan_contribution(client, owner_id: str, plans: list[dict], portfolio: pd.DataFrame, *, plan: str,
                             month: str, amount: float, price=None, add_lot=True, position=None,
                             confirm=False) -> dict:
    if amount is None or float(amount) <= 0:
        raise ValueError("amount debe ser mayor que 0")
    if price is not None and float(price) <= 0:
        raise ValueError("price debe ser mayor que 0")
    target = resolve_plan(plans, plan)
    return _rpc(client, "mcp_record_plan_contribution", {
        "p_owner": owner_id,
        "p_plan_id": target["id"],
        "p_month": month,
        "p_amount": float(amount),
        "p_price": _num(price),
        "p_add_lot": bool(add_lot),
        "p_position_id": resolve_position(portfolio, position) if position else None,
        "p_confirm": bool(confirm),
    })
