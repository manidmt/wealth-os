"""Propuestas deterministas de Compra / Venta / Rebalanceo con Impacto Fiscal FIFO Español.

100% aritmética determinista en Python (cero aritmética delegada al LLM):
- Compara pesos actuales vs pesos objetivo (modelo core-satélite de allocation_settings
  o pesos personalizados por tramo/activo) y calcula desviaciones en puntos porcentuales.
- Modo aportación ("solo compras" / neteo): reparte `new_cash_eur` al céntimo entre los
  tramos/posiciones infraponderados sin vender ni generar peaje fiscal.
- Alertas de sobrepeso (> `band_pct` puntos sobre objetivo): simula qué lotes concretos
  saldrían primero según el método FIFO obligatorio en España (art. 37.2 LIRPF), su
  antigüedad, plusvalía/minusvalía exacta, impuesto estimado en la Base del Ahorro IRPF
  (19% / 21% / 23% / 27% / 30%) y avisos de cosecha de pérdidas + regla anti-aplicación
  de 2 meses (art. 33.5.f LIRPF). Nunca ejecuta órdenes.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
import math

import pandas as pd

SLEEVES = ("rv", "rf", "gold", "btc")

SLEEVE_LABELS: dict[str, str] = {
    "rv": "Renta variable",
    "rf": "Renta fija y liquidez",
    "gold": "Oro",
    "btc": "Bitcoin",
}

DEFAULT_ALLOCATION_SETTINGS: dict[str, Any] = {
    "target_rv": 65.0,
    "target_rf": 10.0,
    "target_gold": 12.0,
    "target_btc": 13.0,
    "satellite_cap_pct": 15.0,
    "emergency_target_eur": 9000.0,
    "band_pts": 5.0,
    "ritual_month": 1,
}

# Escala estatal + autonómica general de la Base Imponible del Ahorro IRPF (España, vigente)
IRPF_SAVINGS_BRACKETS: tuple[tuple[float, float | None, float], ...] = (
    (0.0, 6_000.0, 0.19),
    (6_000.0, 50_000.0, 0.21),
    (50_000.0, 200_000.0, 0.23),
    (200_000.0, 300_000.0, 0.27),
    (300_000.0, None, 0.30),
)

ANTI_APPLICATION_DAYS = 62  # ~2 meses (art. 33.5.f LIRPF para valores cotizados homogéneos)


# ─── Carga opcional desde Supabase con degradación limpia ─────────────────────


def load_all_lots(client: Any, owner_id: str) -> list[dict[str, Any]]:
    """Lee todos los lotes de compra del usuario ordenados por FIFO (date ASC, created_at ASC)."""
    if client is None or not owner_id:
        return []
    try:
        rows = (
            client.table("position_lots")
            .select("id, position_id, date, quantity, price, notes, plan_contribution_id, created_at")
            .eq("user_id", owner_id)
            .order("date")
            .execute()
            .data
        ) or []
        return sorted(
            rows,
            key=lambda r: (
                str(r.get("date") or "1970-01-01")[:10],
                str(r.get("created_at") or ""),
                str(r.get("id") or ""),
            ),
        )
    except Exception:  # noqa: BLE001
        return []


def load_allocation_settings(client: Any, owner_id: str) -> dict[str, Any]:
    """Lee allocation_settings de Supabase; si no existe fila o política, usa valores por defecto."""
    base = dict(DEFAULT_ALLOCATION_SETTINGS, source="defaults")
    if client is None or not owner_id:
        return base
    try:
        rows = (
            client.table("allocation_settings")
            .select(
                "target_rv, target_rf, target_gold, target_btc, "
                "satellite_cap_pct, emergency_target_eur, band_pts, ritual_month"
            )
            .eq("user_id", owner_id)
            .execute()
            .data
        ) or []
        if not rows:
            return base
        row = rows[0]
        return {
            "target_rv": float(row.get("target_rv", 65.0)),
            "target_rf": float(row.get("target_rf", 10.0)),
            "target_gold": float(row.get("target_gold", 12.0)),
            "target_btc": float(row.get("target_btc", 13.0)),
            "satellite_cap_pct": float(row.get("satellite_cap_pct", 15.0)),
            "emergency_target_eur": float(row.get("emergency_target_eur", 9000.0)),
            "band_pts": float(row.get("band_pts", 5.0)),
            "ritual_month": int(row.get("ritual_month", 1)),
            "source": "supabase",
        }
    except Exception:  # noqa: BLE001
        return base


# ─── Fiscalidad española: Escala del Ahorro IRPF + FIFO ───────────────────────


def _cumulative_irpf_tax(taxable_base: float) -> float:
    if taxable_base <= 0:
        return 0.0
    total = 0.0
    for lower, upper, rate in IRPF_SAVINGS_BRACKETS:
        if taxable_base <= lower:
            break
        top = taxable_base if upper is None else min(taxable_base, upper)
        total += (top - lower) * rate
    return total


def calculate_spanish_irpf_savings_tax(
    gain_eur: float,
    *,
    prior_realized_gain_eur: float = 0.0,
) -> dict[str, Any]:
    """Calcula la cuota íntegra estimada en la Base del Ahorro IRPF española.

    Soporta plusvalías previas ya realizadas en el ejercicio (`prior_realized_gain_eur`)
    para aplicar el tipo marginal exacto cuando la venta cruza de tramo (6k€, 50k€, 200k€, 300k€).
    """
    prior = max(0.0, float(prior_realized_gain_eur or 0.0))
    gain = float(gain_eur or 0.0)
    if gain <= 0:
        return {
            "taxableGainEur": 0.0,
            "priorRealizedGainEur": round(prior, 2),
            "estimatedTaxEur": 0.0,
            "effectiveTaxRatePct": 0.0,
            "bracketsApplied": [],
        }

    start = prior
    end = prior + gain
    brackets_applied: list[dict[str, Any]] = []
    total_tax = 0.0

    for lower, upper, rate in IRPF_SAVINGS_BRACKETS:
        seg_start = max(start, lower)
        seg_end = end if upper is None else min(end, upper)
        if seg_end > seg_start:
            taxed_slice = seg_end - seg_start
            slice_tax = taxed_slice * rate
            total_tax += slice_tax
            brackets_applied.append({
                "fromEur": round(lower, 2),
                "toEur": round(upper, 2) if upper is not None else None,
                "ratePct": round(rate * 100, 1),
                "taxableSliceEur": round(taxed_slice, 2),
                "taxEur": round(slice_tax, 2),
            })

    return {
        "taxableGainEur": round(gain, 2),
        "priorRealizedGainEur": round(prior, 2),
        "estimatedTaxEur": round(total_tax, 2),
        "effectiveTaxRatePct": round((total_tax / gain) * 100, 2),
        "bracketsApplied": brackets_applied,
    }


def _parse_iso_date(raw: Any, fallback: date) -> date:
    if raw is None or (isinstance(raw, float) and math.isnan(raw)):
        return fallback
    text = str(raw).strip()[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return fallback


def simulate_fifo_sale(
    position: dict[str, Any],
    lots: list[dict[str, Any]],
    sell_amount_eur: float,
    *,
    today: date | None = None,
    active_plan_names: list[str] | None = None,
    prior_realized_gain_eur: float = 0.0,
) -> dict[str, Any]:
    """Simula qué lotes concretos salen primero por FIFO español para vender `sell_amount_eur`."""
    ref_today = today or date.today()
    fx = float(position.get("fx_to_eur") or 1.0)
    if not math.isfinite(fx) or fx <= 0:
        fx = 1.0

    unit_price_native = float(position.get("current_price") or 0.0)
    unit_price_eur = unit_price_native * fx
    pos_qty = float(position.get("quantity") or 0.0)
    avg_cost_native = float(position.get("avg_cost") or 0.0)
    asset_type = str(position.get("asset_type") or "other").strip().lower()

    if unit_price_eur <= 0 or pos_qty <= 0 or sell_amount_eur <= 0:
        return {
            "positionId": str(position.get("id") or ""),
            "name": str(position.get("asset_name") or ""),
            "ticker": position.get("ticker"),
            "sellAmountEur": 0.0,
            "fifoLots": [],
            "error": "Precio o cantidad insuficiente para simular venta FIFO",
        }

    max_value_eur = pos_qty * unit_price_eur
    effective_sell_eur = min(float(sell_amount_eur), max_value_eur)
    units_needed = effective_sell_eur / unit_price_eur

    # Orden FIFO estricto: fecha de adquisición más antigua primero
    sorted_lots = sorted(
        [l for l in lots if float(l.get("quantity") or 0) > 0],
        key=lambda r: (
            str(r.get("date") or "1970-01-01")[:10],
            str(r.get("created_at") or ""),
            str(r.get("id") or ""),
        ),
    )

    normalized_lots: list[dict[str, Any]] = [
        {
            "id": str(l.get("id") or f"lot-{idx + 1}"),
            "date": _parse_iso_date(l.get("date"), ref_today),
            "quantity": float(l["quantity"]),
            "price_native": float(l["price"]),
            "synthetic": False,
        }
        for idx, l in enumerate(sorted_lots)
    ]

    lots_qty_sum = sum(l["quantity"] for l in normalized_lots)
    if lots_qty_sum + 1e-8 < pos_qty:
        missing_qty = pos_qty - lots_qty_sum
        opened_date = _parse_iso_date(position.get("created_at"), ref_today)
        # Lote sintético si la posición histórica no tiene desglose completo en position_lots
        normalized_lots.insert(
            0,
            {
                "id": "synthetic-initial-lot",
                "date": opened_date,
                "quantity": missing_qty,
                "price_native": avg_cost_native if avg_cost_native > 0 else unit_price_native,
                "synthetic": True,
            },
        )

    consumed: list[dict[str, Any]] = []
    remaining_units = units_needed
    total_cost_eur = 0.0
    total_proceeds_eur = 0.0
    gross_gains_eur = 0.0
    gross_losses_eur = 0.0

    for lot in normalized_lots:
        if remaining_units <= 1e-9:
            break
        avail = lot["quantity"]
        take_qty = min(avail, remaining_units)
        left_qty = max(0.0, avail - take_qty)
        buy_price_eur = lot["price_native"] * fx
        cost_eur = take_qty * buy_price_eur
        proceeds_eur = take_qty * unit_price_eur
        gain_loss_eur = proceeds_eur - cost_eur
        gain_loss_pct = ((proceeds_eur / cost_eur) - 1.0) * 100.0 if cost_eur > 0 else 0.0
        holding_days = max(0, (ref_today - lot["date"]).days)

        total_cost_eur += cost_eur
        total_proceeds_eur += proceeds_eur
        if gain_loss_eur >= 0:
            gross_gains_eur += gain_loss_eur
        else:
            gross_losses_eur += gain_loss_eur

        consumed.append({
            "lotId": lot["id"],
            "purchaseDate": lot["date"].isoformat(),
            "holdingDays": holding_days,
            "holdingYears": round(holding_days / 365.25, 2),
            "disposition": "full" if left_qty <= 1e-8 else "partial",
            "lotQuantityTotal": round(avail, 8),
            "quantitySold": round(take_qty, 8),
            "quantityRemaining": round(left_qty, 8),
            "buyPriceEur": round(buy_price_eur, 4),
            "sellPriceEur": round(unit_price_eur, 4),
            "costBasisEur": round(cost_eur, 2),
            "proceedsEur": round(proceeds_eur, 2),
            "gainLossEur": round(gain_loss_eur, 2),
            "gainLossPct": round(gain_loss_pct, 2),
            "syntheticLot": lot["synthetic"],
        })
        remaining_units -= take_qty

    net_gain_loss_eur = total_proceeds_eur - total_cost_eur
    has_any_loss_lot = gross_losses_eur < -0.005

    # Comprobación determinista de la regla anti-aplicación de 2 meses (art. 33.5.f LIRPF)
    recent_lot_dates = sorted({
        l["date"].isoformat()
        for l in normalized_lots
        if not l["synthetic"] and 0 <= (ref_today - l["date"]).days <= ANTI_APPLICATION_DAYS
    })
    active_plans = active_plan_names or []

    tax_calc = calculate_spanish_irpf_savings_tax(
        net_gain_loss_eur,
        prior_realized_gain_eur=prior_realized_gain_eur,
    )

    warnings: list[str] = []
    if any(c["syntheticLot"] for c in consumed):
        warnings.append(
            "Posición sin todos los lotes desglosados en position_lots: se usó el coste medio "
            "para la parte sin lote. Verifica el extracto FIFO de tu broker antes de vender."
        )

    if net_gain_loss_eur < 0 or has_any_loss_lot:
        msg = (
            "Regla anti-aplicación de 2 meses (art. 33.5.f LIRPF): las minusvalías en valores "
            "cotizados homogéneos NO pueden integrarse fiscalmente si compraste en los 2 meses "
            "anteriores o vuelves a comprar el mismo valor (o ETF idéntico) en los 2 meses posteriores."
        )
        warnings.append(msg)
        if recent_lot_dates:
            warnings.append(
                f"Bloqueo potencial detectado: existen compras recientes de esta posición en los últimos "
                f"2 meses ({', '.join(recent_lot_dates)})."
            )
        if active_plans:
            warnings.append(
                f"Plan DCA activo vinculado ({', '.join(active_plans)}): si cosechas pérdidas, pausa "
                "la aportación periódica durante los 2 meses siguientes para no activar la regla anti-aplicación."
            )

    traspaso_hint = None
    if asset_type == "fund":
        traspaso_hint = (
            "Fondo de inversión: en España puedes rebalancear mediante TRASPASO entre fondos "
            "(art. 94 LIRPF) difiriendo el 100% del impacto fiscal FIFO mostrado aquí (que solo "
            "aplicaría en caso de reembolso a cuenta corriente, sujeto a retención del 19%)."
        )

    return {
        "positionId": str(position.get("id") or ""),
        "name": str(position.get("asset_name") or ""),
        "ticker": position.get("ticker") or None,
        "isin": position.get("isin") or None,
        "assetType": asset_type,
        "requestedSellEur": round(float(sell_amount_eur), 2),
        "sellAmountEur": round(total_proceeds_eur, 2),
        "totalUnitsSold": round(units_needed - max(0.0, remaining_units), 8),
        "totalCostBasisEur": round(total_cost_eur, 2),
        "netGainLossEur": round(net_gain_loss_eur, 2),
        "grossGainsEur": round(gross_gains_eur, 2),
        "grossLossesEur": round(gross_losses_eur, 2),
        "taxOutcome": (
            "taxable_gain" if net_gain_loss_eur > 0.005
            else ("tax_loss_harvest" if net_gain_loss_eur < -0.005 else "neutral")
        ),
        "estimatedIrpfTaxEur": tax_calc["estimatedTaxEur"],
        "effectiveTaxRatePct": tax_calc["effectiveTaxRatePct"],
        "irpfBracketsApplied": tax_calc["bracketsApplied"],
        "netProceedsAfterTaxEur": round(total_proceeds_eur - tax_calc["estimatedTaxEur"], 2),
        "taxLossHarvestEur": round(abs(net_gain_loss_eur), 2) if net_gain_loss_eur < -0.005 else 0.0,
        "antiApplicationRule": {
            "applies": bool(net_gain_loss_eur < -0.005 or has_any_loss_lot),
            "windowDays": ANTI_APPLICATION_DAYS,
            "recentPurchaseWithin2Months": bool(recent_lot_dates),
            "recentPurchaseDates": recent_lot_dates,
            "activeDcaPlanConflict": bool(active_plans and (net_gain_loss_eur < -0.005 or has_any_loss_lot)),
            "activeDcaPlans": active_plans,
        },
        "traspasoEligible": asset_type == "fund",
        "traspasoNote": traspaso_hint,
        "fifoLots": consumed,
        "warnings": warnings,
    }


# ─── Reparto determinista de aportación ("neteo" al céntimo) ──────────────────


def split_contribution_eur(
    new_cash_eur: float,
    buckets: list[dict[str, Any]],
    *,
    band_pct: float,
) -> dict[str, float]:
    """Reparte `new_cash_eur` entre los tramos/activos no sobreponderados, al céntimo exacto.

    Replica y generaliza `suggestContribution` de wealth-navigator:
    - Tramos por encima de su banda (`deviationPts > band_pct`) reciben 0€ salvo que la
      aportación cubra primero todos los desfases del resto de la cartera.
    - El redondeo se ajusta en céntimos sobre el mayor tramo para cuadrar `sum == new_cash_eur`.
    """
    keys = [b["key"] for b in buckets]
    zero = {k: 0.0 for k in keys}
    if not math.isfinite(new_cash_eur) or new_cash_eur <= 0 or not buckets:
        return zero

    total_cents = round(float(new_cash_eur) * 100)
    if total_cents <= 0:
        return zero
    amount = total_cents / 100.0

    eligible_targets = {
        b["key"]: max(0.0, float(b["targetPct"]))
        for b in buckets
        if not b.get("frozen", False)
    }
    total_target = sum(eligible_targets.values())
    if total_target <= 0:
        return zero

    current_total = sum(float(b["valueEur"]) for b in buckets)
    post_total = current_total + amount

    needs: dict[str, float] = {k: 0.0 for k in keys}
    for b in buckets:
        k = b["key"]
        if b.get("frozen", False) or float(b["deviationPts"]) > band_pct:
            continue
        target_val = (eligible_targets[k] / total_target) * post_total
        needs[k] = max(0.0, target_val - float(b["valueEur"]))

    sum_need = sum(needs.values())
    raw: dict[str, float] = {k: 0.0 for k in keys}
    if sum_need >= amount and sum_need > 0:
        for k in keys:
            raw[k] = amount * (needs[k] / sum_need)
    else:
        rest = amount - sum_need
        for k in keys:
            raw[k] = needs[k] + rest * (eligible_targets.get(k, 0.0) / total_target)

    cents: dict[str, int] = {}
    largest_key = max(eligible_targets, key=lambda k: (raw[k], eligible_targets[k]))
    for k in keys:
        cents[k] = round(raw[k] * 100)
    cents[largest_key] += total_cents - sum(cents.values())

    return {k: round(cents[k] / 100.0, 2) for k in keys}


# ─── Clasificación de cartera y Orquestador Principal ─────────────────────────


def _infer_sleeve(row: dict[str, Any], plan_class_by_pos: dict[str, str]) -> tuple[str, str | None]:
    """Inferencia determinista cuando el usuario aún no ha clasificado alloc_role en la UI."""
    pos_id = str(row.get("id") or "")
    pclass = (plan_class_by_pos.get(pos_id) or "").lower()
    asset_type = str(row.get("asset_type") or "other").lower()
    ticker = str(row.get("ticker") or "").upper()
    name = str(row.get("asset_name") or "").lower()

    if pclass == "btc" or asset_type == "crypto" or ticker in ("BTC", "BTC-USD", "BTC-EUR", "IBIT", "BTCE"):
        return "core", "btc"
    if pclass == "gold" or asset_type == "gold" or any(w in name or w in ticker.lower() for w in ("gold", "oro", "igln", "4gln", "sgld", "xau")):
        return "core", "gold"
    if pclass in ("rf", "bond", "bonds") or asset_type == "bond" or any(w in name or w in ticker.lower() for w in ("renta fija", "bond", "treasury", "monetario", "xeon", "aggh")):
        return "core", "rf"
    if asset_type in ("etf", "fund") or pclass.startswith("rv"):
        return "core", "rv"
    if asset_type == "stock":
        return "satellite", None
    return "core", "rv"


def _normalize_positions(
    df_portfolio: pd.DataFrame | None,
    plans: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], str]:
    if df_portfolio is None or df_portfolio.empty:
        return [], "explicit"

    plan_class_by_pos: dict[str, str] = {}
    for p in plans:
        if p.get("active") and p.get("portfolio_position_id") and p.get("asset_class"):
            plan_class_by_pos[str(p["portfolio_position_id"])] = str(p["asset_class"])

    has_explicit_roles = (
        "alloc_role" in df_portfolio.columns
        and df_portfolio["alloc_role"].dropna().astype(str).str.strip().ne("").any()
    )
    mode = "explicit" if has_explicit_roles else "inferred"

    positions: list[dict[str, Any]] = []
    for _, r in df_portfolio.iterrows():
        raw = r.to_dict()
        asset_type = str(raw.get("asset_type") or "other").strip().lower()
        if asset_type == "broker_cash":
            continue
        qty = float(raw.get("quantity") or 0.0)
        if qty <= 0:
            continue
        fx = float(raw.get("fx_to_eur") or 1.0)
        if not math.isfinite(fx) or fx <= 0:
            fx = 1.0
        cur_price = float(raw.get("current_price") or 0.0)
        avg_cost = float(raw.get("avg_cost") or 0.0)
        val_eur = qty * cur_price * fx
        cost_eur = qty * avg_cost * fx

        if has_explicit_roles:
            role_raw = raw.get("alloc_role")
            role = str(role_raw).strip().lower() if pd.notna(role_raw) and str(role_raw).strip() else None
            sleeve_raw = raw.get("alloc_sleeve")
            sleeve = str(sleeve_raw).strip().lower() if pd.notna(sleeve_raw) and str(sleeve_raw).strip() else None
        else:
            role, sleeve = _infer_sleeve(raw, plan_class_by_pos)

        frozen = bool(raw.get("frozen")) if pd.notna(raw.get("frozen")) else False
        positions.append({
            **raw,
            "id": str(raw.get("id") or raw.get("ticker") or raw.get("asset_name")),
            "asset_name": str(raw.get("asset_name") or ""),
            "ticker": str(raw.get("ticker") or "").strip().upper() or None,
            "isin": str(raw.get("isin") or "").strip().upper() or None,
            "asset_type": asset_type,
            "quantity": qty,
            "current_price": cur_price,
            "avg_cost": avg_cost,
            "fx_to_eur": fx,
            "unit_price_eur": cur_price * fx,
            "market_value_eur": val_eur,
            "cost_basis_eur": cost_eur,
            "alloc_role": role,
            "alloc_sleeve": sleeve if role == "core" else None,
            "frozen": frozen,
        })

    return positions, mode


def _compute_cash_buckets(df_cash: pd.DataFrame | None, emergency_target_eur: float) -> dict[str, float]:
    emergency_bal = 0.0
    liquidity_bal = 0.0
    if df_cash is not None and not df_cash.empty and "balance" in df_cash.columns:
        for _, r in df_cash.iterrows():
            bal = float(r.get("balance") or 0.0)
            role = str(r.get("cash_role") or "liquidity").strip().lower()
            if role == "emergency":
                emergency_bal += bal
            elif role == "liquidity":
                liquidity_bal += bal
    target = max(0.0, float(emergency_target_eur))
    funded = max(0.0, min(target, emergency_bal))
    missing = max(0.0, target - funded)
    investable_cash = max(0.0, emergency_bal - funded) + liquidity_bal
    return {
        "targetEur": round(target, 2),
        "fundedEur": round(funded, 2),
        "missingEur": round(missing, 2),
        "investableCashEur": round(investable_cash, 2),
    }


def _match_position_target(pos: dict[str, Any], custom_targets: dict[str, float]) -> float | None:
    for candidate in (pos.get("id"), pos.get("ticker"), pos.get("isin"), pos.get("asset_name")):
        if not candidate:
            continue
        cand_norm = str(candidate).strip().lower()
        for k, val in custom_targets.items():
            if str(k).strip().lower() == cand_norm:
                return float(val)
    return None


def build_rebalance_proposal(
    df_portfolio: pd.DataFrame | None,
    *,
    lots: list[dict[str, Any]] | None = None,
    df_cash: pd.DataFrame | None = None,
    plans: list[dict[str, Any]] | None = None,
    allocation_settings: dict[str, Any] | None = None,
    new_cash_eur: float | None = None,
    band_pct: float | None = None,
    custom_targets: dict[str, float] | None = None,
    prior_realized_gain_eur: float = 0.0,
    today: date | None = None,
) -> dict[str, Any]:
    """Construye una propuesta determinista de compra (neteo) y rebalanceo con impacto FIFO español."""
    ref_today = today or date.today()
    lots_list = lots or []
    plans_list = plans or []
    settings = {**DEFAULT_ALLOCATION_SETTINGS, **(allocation_settings or {})}

    effective_band = float(settings["band_pts"] if band_pct is None else band_pct)
    if effective_band < 0:
        raise ValueError("band_pct no puede ser negativo")

    # Determina new_cash_eur: explícito > suma mensual de planes activos > 0
    if new_cash_eur is not None:
        if float(new_cash_eur) < 0:
            raise ValueError("new_cash_eur no puede ser negativo")
        cash_contribution = round(float(new_cash_eur), 2)
        cash_source = "explicit"
    else:
        active_monthly = sum(
            float(p["amount"])
            for p in plans_list
            if p.get("active") and p.get("amount") is not None and float(p["amount"]) > 0
        )
        cash_contribution = round(active_monthly, 2)
        cash_source = "active_plans" if cash_contribution > 0 else "none"

    positions, class_mode = _normalize_positions(df_portfolio, plans_list)
    emergency_info = _compute_cash_buckets(df_cash, float(settings["emergency_target_eur"]))

    lots_by_pos: dict[str, list[dict[str, Any]]] = {}
    for l in lots_list:
        pid = str(l.get("position_id") or "")
        if pid:
            lots_by_pos.setdefault(pid, []).append(l)

    active_plans_by_pos: dict[str, list[str]] = {}
    for p in plans_list:
        if p.get("active") and p.get("portfolio_position_id"):
            active_plans_by_pos.setdefault(str(p["portfolio_position_id"]), []).append(str(p.get("name") or ""))

    # ¿`custom_targets` son tramos core (rv/rf/gold/btc) o posiciones individuales?
    position_target_mode = False
    sleeve_targets = {
        "rv": float(settings["target_rv"]),
        "rf": float(settings["target_rf"]),
        "gold": float(settings["target_gold"]),
        "btc": float(settings["target_btc"]),
    }
    if custom_targets:
        norm_keys = {str(k).strip().lower(): float(v) for k, v in custom_targets.items()}
        if any(v < 0 for v in norm_keys.values()):
            raise ValueError("Los pesos objetivo no pueden ser negativos")
        if set(norm_keys.keys()) <= set(SLEEVES):
            for s in SLEEVES:
                sleeve_targets[s] = norm_keys.get(s, 0.0)
        else:
            position_target_mode = True

    buckets: list[dict[str, Any]] = []
    buy_orders: list[dict[str, Any]] = []
    overweight_alerts: list[dict[str, Any]] = []
    sell_proposals: list[dict[str, Any]] = []
    unclassified_out: list[dict[str, Any]] = []

    running_prior_gain = max(0.0, float(prior_realized_gain_eur or 0.0))

    if position_target_mode and custom_targets:
        class_mode = "position_targets"
        total_val = sum(p["market_value_eur"] for p in positions)
        raw_target_sum = sum(float(v) for v in custom_targets.values())
        if raw_target_sum <= 0:
            raise ValueError("La suma de custom_targets debe ser mayor que 0")

        for p in positions:
            matched_t = _match_position_target(p, custom_targets) or 0.0
            norm_t = (matched_t / raw_target_sum) * 100.0
            w_pct = (p["market_value_eur"] / total_val) * 100.0 if total_val > 0 else 0.0
            dev_pts = w_pct - norm_t
            status = "over" if dev_pts > effective_band else ("under" if dev_pts < -effective_band else "ok")
            buckets.append({
                "key": p["id"],
                "label": p["asset_name"],
                "ticker": p["ticker"],
                "valueEur": round(p["market_value_eur"], 2),
                "weightPct": round(w_pct, 2),
                "targetPct": round(norm_t, 2),
                "deviationPts": round(dev_pts, 2),
                "status": status,
                "frozen": p["frozen"],
                "_positions": [p],
            })
        reference_total_eur = total_val
        satellites_summary = None
    else:
        sleeve_positions: dict[str, list[dict[str, Any]]] = {s: [] for s in SLEEVES}
        satellite_positions: list[dict[str, Any]] = []
        for p in positions:
            if p["alloc_role"] == "core" and p["alloc_sleeve"] in SLEEVES:
                sleeve_positions[p["alloc_sleeve"]].append(p)
            elif p["alloc_role"] == "satellite":
                satellite_positions.append(p)
            else:
                unclassified_out.append({
                    "positionId": p["id"],
                    "name": p["asset_name"],
                    "ticker": p["ticker"],
                    "marketValueEur": round(p["market_value_eur"], 2),
                })

        sleeve_vals = {
            s: sum(p["market_value_eur"] for p in sleeve_positions[s])
            + (emergency_info["investableCashEur"] if s == "rf" else 0.0)
            for s in SLEEVES
        }
        core_total = sum(sleeve_vals.values())
        target_sum = sum(sleeve_targets.values()) or 100.0

        for s in SLEEVES:
            val = sleeve_vals[s]
            t_pct = (sleeve_targets[s] / target_sum) * 100.0
            w_pct = (val / core_total) * 100.0 if core_total > 0 else 0.0
            dev_pts = w_pct - t_pct
            status = "over" if dev_pts > effective_band else ("under" if dev_pts < -effective_band else "ok")
            all_frozen = bool(sleeve_positions[s]) and all(p["frozen"] for p in sleeve_positions[s])
            buckets.append({
                "key": s,
                "label": SLEEVE_LABELS[s],
                "valueEur": round(val, 2),
                "weightPct": round(w_pct, 2),
                "targetPct": round(t_pct, 2),
                "deviationPts": round(dev_pts, 2),
                "status": status,
                "frozen": all_frozen,
                "_positions": sleeve_positions[s],
            })

        sat_val = sum(p["market_value_eur"] for p in satellite_positions)
        investable_eur = core_total + sat_val
        sat_weight = (sat_val / investable_eur) * 100.0 if investable_eur > 0 else 0.0
        sat_cap = float(settings["satellite_cap_pct"])
        satellites_summary = {
            "valueEur": round(sat_val, 2),
            "weightPct": round(sat_weight, 2),
            "capPct": round(sat_cap, 2),
            "overCap": sat_weight > sat_cap,
            "excessEur": round(max(0.0, sat_val - (sat_cap / 100.0) * investable_eur), 2),
        }
        reference_total_eur = core_total

    # 1) Modo aportación / "solo compras" (neteo sin vender ni tributar)
    split_by_bucket = split_contribution_eur(cash_contribution, buckets, band_pct=effective_band)
    post_total = reference_total_eur + cash_contribution

    allocation_rows: list[dict[str, Any]] = []
    for b in buckets:
        k = b["key"]
        add_eur = split_by_bucket.get(k, 0.0)
        post_val = b["valueEur"] + add_eur
        post_w = round((post_val / post_total) * 100.0, 2) if post_total > 0 else 0.0
        allocation_rows.append({
            "key": k,
            "label": b["label"],
            **({"ticker": b["ticker"]} if "ticker" in b else {}),
            "valueEur": b["valueEur"],
            "weightPct": b["weightPct"],
            "targetPct": b["targetPct"],
            "deviationPts": b["deviationPts"],
            "status": b["status"],
            "suggestedBuyEur": add_eur,
            "postContributionWeightPct": post_w,
        })

        if add_eur > 0:
            eligible_pos = [p for p in b["_positions"] if not p["frozen"]]
            if eligible_pos:
                # Prioriza posición con plan DCA activo en este tramo; si no, la de mayor peso en el tramo
                plan_linked = [p for p in eligible_pos if p["id"] in active_plans_by_pos]
                chosen = sorted(
                    plan_linked or eligible_pos,
                    key=lambda p: p["market_value_eur"],
                    reverse=True,
                )[0]
                u_price = chosen["unit_price_eur"]
                buy_orders.append({
                    "bucket": k,
                    "bucketLabel": b["label"],
                    "positionId": chosen["id"],
                    "name": chosen["asset_name"],
                    "ticker": chosen["ticker"],
                    "isin": chosen["isin"],
                    "amountEur": add_eur,
                    "unitPriceEur": round(u_price, 4) if u_price > 0 else None,
                    "estimatedUnits": round(add_eur / u_price, 6) if u_price > 0 else None,
                    "taxImpactEur": 0.0,
                })
            else:
                buy_orders.append({
                    "bucket": k,
                    "bucketLabel": b["label"],
                    "positionId": None,
                    "name": f"Nuevo activo o liquidez para {b['label']}",
                    "ticker": None,
                    "isin": None,
                    "amountEur": add_eur,
                    "unitPriceEur": None,
                    "estimatedUnits": None,
                    "taxImpactEur": 0.0,
                    "note": "No hay posición desbloqueada asignada a este tramo en cartera.",
                })

    # 2) Alertas de sobrepeso (> band_pct) + Simulación de venta FIFO española
    for b in buckets:
        if b["deviationPts"] <= effective_band or reference_total_eur <= 0:
            continue
        target_val_eur = (b["targetPct"] / 100.0) * reference_total_eur
        upper_band_val_eur = (min(100.0, b["targetPct"] + effective_band) / 100.0) * reference_total_eur
        trim_to_target = max(0.0, b["valueEur"] - target_val_eur)
        trim_to_band = max(0.0, b["valueEur"] - upper_band_val_eur)

        overweight_alerts.append({
            "bucket": b["key"],
            "label": b["label"],
            "weightPct": b["weightPct"],
            "targetPct": b["targetPct"],
            "deviationPts": b["deviationPts"],
            "bandPct": effective_band,
            "trimToTargetEur": round(trim_to_target, 2),
            "trimToBandEur": round(trim_to_band, 2),
        })

        remaining_trim = trim_to_target
        # Vende de las posiciones desbloqueadas del tramo (o todas si todas están congeladas, marcando aviso)
        sell_candidates = [p for p in b["_positions"] if not p["frozen"]] or list(b["_positions"])
        sell_candidates.sort(key=lambda p: p["market_value_eur"], reverse=True)

        for pos in sell_candidates:
            if remaining_trim <= 0.01:
                break
            pos_sell_eur = min(remaining_trim, pos["market_value_eur"])
            if pos_sell_eur <= 0.01:
                continue
            sim = simulate_fifo_sale(
                pos,
                lots_by_pos.get(pos["id"], []),
                pos_sell_eur,
                today=ref_today,
                active_plan_names=active_plans_by_pos.get(pos["id"], []),
                prior_realized_gain_eur=running_prior_gain,
            )
            sim["bucket"] = b["key"]
            sim["bucketLabel"] = b["label"]
            if pos["frozen"]:
                sim["warnings"].insert(
                    0,
                    "Esta posición está marcada como congelada (frozen): revisa si prefieres corregir el sobrepeso solo con futuras aportaciones.",
                )
            if sim.get("netGainLossEur", 0.0) > 0:
                running_prior_gain += sim["netGainLossEur"]
            sell_proposals.append(sim)
            remaining_trim -= sim.get("sellAmountEur", 0.0)

    # 3) Candidatos opcionales de cosecha de pérdidas fiscales (Tax-Loss Harvesting) en toda la cartera
    tlh_candidates: list[dict[str, Any]] = []
    already_in_sells = {s["positionId"] for s in sell_proposals}
    for pos in positions:
        unrealized_eur = pos["market_value_eur"] - pos["cost_basis_eur"]
        if unrealized_eur < -10.0 and pos["id"] not in already_in_sells:
            sim_full = simulate_fifo_sale(
                pos,
                lots_by_pos.get(pos["id"], []),
                pos["market_value_eur"],
                today=ref_today,
                active_plan_names=active_plans_by_pos.get(pos["id"], []),
            )
            if sim_full.get("netGainLossEur", 0.0) < -10.0:
                tlh_candidates.append({
                    "positionId": pos["id"],
                    "name": pos["asset_name"],
                    "ticker": pos["ticker"],
                    "marketValueEur": round(pos["market_value_eur"], 2),
                    "latentLossEur": sim_full["netGainLossEur"],
                    "potentialTaxShield19PctEur": round(abs(sim_full["netGainLossEur"]) * 0.19, 2),
                    "recentPurchaseWithin2Months": sim_full["antiApplicationRule"]["recentPurchaseWithin2Months"],
                    "activeDcaPlanConflict": sim_full["antiApplicationRule"]["activeDcaPlanConflict"],
                })

    total_sell_eur = round(sum(s.get("sellAmountEur", 0.0) for s in sell_proposals), 2)
    total_tax_eur = round(sum(s.get("estimatedIrpfTaxEur", 0.0) for s in sell_proposals), 2)
    total_net_gain_eur = round(sum(s.get("netGainLossEur", 0.0) for s in sell_proposals), 2)

    return {
        "asOf": ref_today.isoformat(),
        "classificationMode": class_mode,
        "settingsSource": settings.get("source", "defaults"),
        "bandPct": effective_band,
        "referencePortfolioEur": round(reference_total_eur, 2),
        "emergencyCushion": emergency_info,
        "satellites": satellites_summary,
        "unclassifiedPositions": unclassified_out,
        "allocation": allocation_rows,
        "contributionMode": {
            "newCashEur": cash_contribution,
            "newCashSource": cash_source,
            "splitByBucketEur": split_by_bucket,
            "buyProposals": buy_orders,
            "totalTaxImpactEur": 0.0,
            "emergencyWarning": (
                f"Faltan {emergency_info['missingEur']:.2f} € para completar el colchón de emergencia "
                f"({emergency_info['targetEur']:.2f} €)."
                if emergency_info["missingEur"] > 0
                else None
            ),
        },
        "rebalanceSellMode": {
            "hasOverweightBeyondBand": bool(overweight_alerts),
            "overweightAlerts": overweight_alerts,
            "sellProposals": sell_proposals,
            "summary": {
                "totalGrossSellEur": total_sell_eur,
                "totalNetRealizedGainLossEur": total_net_gain_eur,
                "totalEstimatedIrpfTaxEur": total_tax_eur,
                "totalNetProceedsAfterTaxEur": round(total_sell_eur - total_tax_eur, 2),
                "priorRealizedGainEur": round(max(0.0, float(prior_realized_gain_eur or 0.0)), 2),
            },
        },
        "taxLossHarvestCandidates": tlh_candidates,
        "executable": False,
        "currency": "EUR",
        "auditNote": (
            "Propuesta determinista de solo lectura (CERO órdenes ejecutadas). "
            "Cálculo según FIFO obligatorio en España (art. 37.2 LIRPF) y escala estatal/autonómica "
            "general de la Base del Ahorro IRPF (19% hasta 6k€, 21% 6k–50k€, 23% 50k–200k€, "
            "27% 200k–300k€, 30% >300k€)."
        ),
    }
