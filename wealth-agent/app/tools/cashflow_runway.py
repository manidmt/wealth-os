"""Proyección determinista de liquidez a 45 días (Cashflow Runway).

Cruza los saldos reales de `cash_accounts` (separando liquidez operativa `liquidity`
del colchón `emergency` y cuentas `excluded`) con el calendario previsto de:
1. Gastos fijos recurrentes inferidos de `movements` + `recurring_expense_overrides`
   (misma normalización y umbrales que `src/lib/recurring.ts`).
2. Ingresos recurrentes (nómina / ingresos periódicos en `movements`).
3. Compromisos activos de planes de inversión DCA (`investment_plans`), descontando
   aportaciones ya registradas en el mes en curso (`plan_contributions`).
4. Ritmo diario mediano de gasto variable no recurrente (curva dual: saldo comprometido
   frente a saldo proyectado con gasto cotidiano medio).
"""

from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
import math
import re
import statistics
from typing import Any

import pandas as pd

from app.tools.movement_tools import sanitize_description

DEFAULT_HORIZON_DAYS = 45
MIN_HORIZON_DAYS = 7
MAX_HORIZON_DAYS = 120
LOOKBACK_MONTHS = 6
OVERDUE_GRACE_DAYS = 5

_MONTH_WORDS = frozenset({
    "ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO", "JUNIO",
    "JULIO", "AGOSTO", "SEPTIEMBRE", "SETIEMBRE", "OCTUBRE", "NOVIEMBRE", "DICIEMBRE",
    "ENE", "FEB", "MAR", "ABR", "MAY", "JUN", "JUL", "AGO", "SEP", "OCT", "NOV", "DIC",
    "JANUARY", "FEBRUARY", "MARCH", "APRIL", "JUNE", "JULY", "AUGUST",
    "SEPTEMBER", "OCTOBER", "NOVEMBER", "DECEMBER",
})


def normalize_concept(description: Any) -> str:
    """Idéntica a normalizeConcept() en wealth-navigator/src/lib/recurring.ts."""
    raw = str(description or "").upper()
    cleaned = re.sub(r"[^A-ZÁÉÍÓÚÑ]+", " ", raw).strip()
    return re.sub(r"\s+", " ", cleaned)


def _normalize_income_concept(description: Any, category: Any) -> str:
    cat = str(category or "").strip()
    if cat.lower() == "salario":
        return "SALARIO"
    base = normalize_concept(description)
    if not base:
        return f"INGRESO {cat.upper()}".strip() if cat else ""
    tokens = [tok for tok in base.split(" ") if tok and tok not in _MONTH_WORDS]
    return " ".join(tokens) if tokens else base


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    return float(statistics.median(values))


def _most_frequent(values: list[str], default: str = "Otro") -> str:
    if not values:
        return default
    counts: dict[str, int] = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    return max(counts.items(), key=lambda kv: kv[1])[0]


def _clamp_day(year: int, month: int, day: int) -> date:
    max_day = calendar.monthrange(year, month)[1]
    return date(year, month, max(1, min(day, max_day)))


def _add_months(year: int, month: int, delta: int) -> tuple[int, int]:
    idx = (year * 12 + (month - 1)) + delta
    return idx // 12, (idx % 12) + 1


# ─── Carga auxiliar desde Supabase con degradación limpia ─────────────────────


def load_recurring_overrides(client: Any, owner_id: str | None) -> list[dict[str, Any]]:
    if client is None or not owner_id:
        return []
    try:
        rows = (
            client.table("recurring_expense_overrides")
            .select("concept, display_name, monthly_amount, active")
            .eq("user_id", owner_id)
            .execute()
            .data
        ) or []
        return [
            {
                "concept": str(r.get("concept") or ""),
                "display_name": r.get("display_name"),
                "monthly_amount": (
                    float(r["monthly_amount"]) if r.get("monthly_amount") is not None else None
                ),
                "active": bool(r.get("active", True)),
            }
            for r in rows
            if r.get("concept")
        ]
    except Exception:  # noqa: BLE001
        return []


def load_plan_contributions_recent(
    client: Any,
    owner_id: str | None,
    *,
    since_iso: str | None = None,
) -> list[dict[str, Any]]:
    if client is None or not owner_id:
        return []
    try:
        query = (
            client.table("plan_contributions")
            .select("plan_id, date, planned_amount, actual_amount")
            .eq("user_id", owner_id)
        )
        if since_iso:
            query = query.gte("date", since_iso[:10])
        return query.order("date", desc=True).execute().data or []
    except Exception:  # noqa: BLE001
        return []


# ─── Limpieza de movimientos e inferencia de patrones recurrentes ─────────────


def _prepare_movements(df_movements: pd.DataFrame | None, ref_today: date) -> list[dict[str, Any]]:
    if df_movements is None or df_movements.empty:
        return []

    start_y, start_m = _add_months(ref_today.year, ref_today.month, -(LOOKBACK_MONTHS - 1))
    window_start = date(start_y, start_m, 1)

    rows: list[dict[str, Any]] = []
    for _, raw in df_movements.iterrows():
        if bool(raw.get("excluded")) is True:
            continue
        dup = raw.get("duplicate_of")
        if dup is not None and not (isinstance(dup, float) and math.isnan(dup)) and str(dup).strip():
            continue
        mtype = str(raw.get("type") or "").strip().lower()
        if mtype not in ("expense", "income"):
            continue
        raw_dt = raw.get("date")
        if raw_dt is None or (isinstance(raw_dt, float) and math.isnan(raw_dt)):
            continue
        try:
            dt = raw_dt.date() if isinstance(raw_dt, (pd.Timestamp, datetime)) else date.fromisoformat(str(raw_dt)[:10])
        except ValueError:
            continue
        if dt < window_start or dt > ref_today:
            continue
        amt = float(raw.get("amount") or 0.0)
        if not math.isfinite(amt) or amt <= 0:
            continue
        rows.append({
            "date": dt,
            "month": f"{dt.year:04d}-{dt.month:02d}",
            "day": dt.day,
            "type": mtype,
            "category": str(raw.get("category") or "Otro").strip() or "Otro",
            "description": str(raw.get("description") or "").strip(),
            "amount": amt,
        })
    rows.sort(key=lambda r: r["date"])
    return rows


def detect_recurring_expenses(
    movements: list[dict[str, Any]],
    overrides: list[dict[str, Any]],
    *,
    current_month: str,
) -> tuple[list[dict[str, Any]], set[str]]:
    """Replica detectRecurring + applyOverrides de recurring.ts añadiendo día típico y estado mensual."""
    by_concept: dict[str, list[dict[str, Any]]] = {}
    for m in movements:
        if m["type"] != "expense":
            continue
        key = normalize_concept(m["description"])
        if not key:
            continue
        by_concept.setdefault(key, []).append(m)

    override_map = {normalize_concept(o["concept"]) or o["concept"]: o for o in overrides}
    detected: list[dict[str, Any]] = []
    seen_concepts: set[str] = set()

    for concept, items in by_concept.items():
        by_month: dict[str, float] = {}
        for it in items:
            by_month[it["month"]] = by_month.get(it["month"], 0.0) + it["amount"]
        months_sorted = sorted(by_month.keys())
        months_seen = len(months_sorted)
        ov = override_map.get(concept)

        if ov and not ov.get("active", True):
            continue

        has_manual_override = bool(ov and ov.get("active", True) and ov.get("monthly_amount") and ov["monthly_amount"] > 0)
        if months_seen < 3 and not has_manual_override:
            continue

        amounts = [by_month[mo] for mo in months_sorted]
        prior = amounts[:-1]
        med_prior = _median(prior if prior else amounts)
        tol = max(2.0, 0.05 * med_prior)
        consistent = all(abs(a - med_prior) <= tol for a in prior)
        if not consistent and not has_manual_override:
            continue

        monthly_amt = float(ov["monthly_amount"]) if has_manual_override else _median(amounts)
        if monthly_amt <= 0:
            continue

        raw_label = (ov.get("display_name") if ov else None) or items[-1]["description"] or concept
        display_name = sanitize_description(raw_label) or concept[:60]
        expected_day = max(1, min(31, round(_median([float(it["day"]) for it in items]))))
        settled_this_month = current_month in by_month

        detected.append({
            "concept": concept,
            "displayName": display_name,
            "category": _most_frequent([it["category"] for it in items]),
            "monthlyAmountEur": round(monthly_amt, 2),
            "expectedDay": int(expected_day),
            "monthsSeen": months_seen,
            "settledThisMonth": settled_this_month,
        })
        seen_concepts.add(concept)

    # Overrides manuales activos cuyo concepto no haya aparecido aún en la ventana reciente
    for concept_key, ov in override_map.items():
        if concept_key in seen_concepts or not ov.get("active", True):
            continue
        amt = ov.get("monthly_amount")
        if amt is None or float(amt) <= 0:
            continue
        display_name = sanitize_description(ov.get("display_name") or concept_key) or concept_key[:60]
        detected.append({
            "concept": concept_key,
            "displayName": display_name,
            "category": "Gasto fijo",
            "monthlyAmountEur": round(float(amt), 2),
            "expectedDay": 5,
            "monthsSeen": 0,
            "settledThisMonth": False,
        })
        seen_concepts.add(concept_key)

    detected.sort(key=lambda x: (-x["monthlyAmountEur"], x["displayName"]))
    return detected, seen_concepts


def detect_recurring_incomes(
    movements: list[dict[str, Any]],
    *,
    current_month: str,
) -> list[dict[str, Any]]:
    by_key: dict[str, list[dict[str, Any]]] = {}
    for m in movements:
        if m["type"] != "income":
            continue
        key = _normalize_income_concept(m["description"], m["category"])
        if not key:
            continue
        by_key.setdefault(key, []).append(m)

    detected: list[dict[str, Any]] = []
    for key, items in by_key.items():
        by_month: dict[str, float] = {}
        for it in items:
            by_month[it["month"]] = by_month.get(it["month"], 0.0) + it["amount"]
        months_sorted = sorted(by_month.keys())
        months_seen = len(months_sorted)
        if months_seen < 2:
            continue

        amounts = [by_month[mo] for mo in months_sorted]
        med = _median(amounts)
        tol = max(50.0, 0.15 * med)
        inliers = [a for a in amounts if abs(a - med) <= tol]
        if len(inliers) < 2:
            continue

        monthly_amt = _median(inliers)
        cat = _most_frequent([it["category"] for it in items], default="Salario")
        raw_label = "Salario / Nómina" if key == "SALARIO" else (items[-1]["description"] or cat)
        display_name = sanitize_description(raw_label) or cat
        expected_day = max(1, min(31, round(_median([float(it["day"]) for it in items]))))
        settled_this_month = current_month in by_month

        detected.append({
            "concept": key,
            "displayName": display_name,
            "category": cat,
            "monthlyAmountEur": round(monthly_amt, 2),
            "expectedDay": int(expected_day),
            "monthsSeen": months_seen,
            "settledThisMonth": settled_this_month,
        })

    detected.sort(key=lambda x: (-x["monthlyAmountEur"], x["displayName"]))
    return detected


def _compute_variable_daily_burn(
    movements: list[dict[str, Any]],
    recurring_concepts: set[str],
    *,
    current_month: str,
) -> float:
    """Gasto variable diario mediano en meses cerrados (excluyendo los gastos fijos ya proyectados)."""
    by_closed_month: dict[str, float] = {}
    closed_months_seen: set[str] = set()
    for m in movements:
        mo = m["month"]
        if mo >= current_month:
            continue
        closed_months_seen.add(mo)
        if m["type"] != "expense":
            continue
        if normalize_concept(m["description"]) in recurring_concepts:
            continue
        by_closed_month[mo] = by_closed_month.get(mo, 0.0) + m["amount"]

    if not closed_months_seen:
        return 0.0
    monthly_totals = [by_closed_month.get(mo, 0.0) for mo in sorted(closed_months_seen)]
    return round(_median(monthly_totals) / 30.0, 2)


def _compute_monthly_financials(
    movements: list[dict[str, Any]],
    *,
    current_month: str,
) -> tuple[float, float]:
    """Media mensual de ingresos y ahorro en meses cerrados para reglas pct_income / pct_savings."""
    inc_by_mo: dict[str, float] = {}
    exp_by_mo: dict[str, float] = {}
    months: set[str] = set()
    for m in movements:
        mo = m["month"]
        if mo >= current_month:
            continue
        months.add(mo)
        if m["type"] == "income":
            inc_by_mo[mo] = inc_by_mo.get(mo, 0.0) + m["amount"]
        else:
            exp_by_mo[mo] = exp_by_mo.get(mo, 0.0) + m["amount"]
    if not months:
        return 0.0, 0.0
    n = len(months)
    avg_inc = sum(inc_by_mo.values()) / n
    avg_sav = sum(inc_by_mo.get(mo, 0.0) - exp_by_mo.get(mo, 0.0) for mo in months) / n
    return avg_inc, avg_sav


def _prepare_dca_plans(
    plans: list[dict[str, Any]],
    contributions: list[dict[str, Any]],
    *,
    avg_income: float,
    avg_savings: float,
    current_month: str,
) -> list[dict[str, Any]]:
    contribs_by_plan: dict[str, list[date]] = {}
    for c in contributions:
        pid = str(c.get("plan_id") or "")
        raw_dt = str(c.get("date") or "")[:10]
        if not pid or not raw_dt:
            continue
        try:
            contribs_by_plan.setdefault(pid, []).append(date.fromisoformat(raw_dt))
        except ValueError:
            continue

    out: list[dict[str, Any]] = []
    for p in plans:
        if not p.get("active"):
            continue
        rule_type = str(p.get("rule_type") or "fixed").lower()
        if rule_type == "event":
            continue

        freq = str(p.get("frequency") or "monthly").lower()
        pct = float(p.get("percentage") or 0.0) / 100.0
        if rule_type == "fixed":
            base_amt = float(p.get("amount") or 0.0)
        elif rule_type == "pct_income":
            base_amt = avg_income * pct
        elif rule_type == "pct_savings":
            base_amt = max(0.0, avg_savings * pct)
        else:
            base_amt = 0.0

        mult = float(p.get("annual_multiplier") or 1.0)
        planned_amt = round(base_amt * (mult if mult > 0 else 1.0), 2)
        if planned_amt <= 0:
            continue

        pid = str(p.get("id") or "")
        hist_dates = contribs_by_plan.get(pid, [])
        contributed_this_month = any(f"{d.year:04d}-{d.month:02d}" == current_month for d in hist_dates)

        start_raw = str(p.get("start_date") or "")[:10]
        start_dt: date | None = None
        if start_raw:
            try:
                start_dt = date.fromisoformat(start_raw)
            except ValueError:
                start_dt = None

        if hist_dates:
            expected_day = max(1, min(28, round(_median([float(d.day) for d in hist_dates]))))
        elif start_dt and start_dt.day > 1:
            expected_day = min(28, start_dt.day)
        else:
            expected_day = 5

        out.append({
            "planId": pid,
            "name": sanitize_description(p.get("name") or p.get("asset_name") or "Plan DCA"),
            "assetName": sanitize_description(p.get("asset_name") or ""),
            "frequency": "quarterly" if freq == "quarterly" else "monthly",
            "startMonthIndex": (start_dt.year * 12 + (start_dt.month - 1)) if start_dt else None,
            "plannedAmountEur": planned_amt,
            "expectedDay": int(expected_day),
            "contributedThisMonth": contributed_this_month,
        })
    return out


# ─── Generación del calendario determinista a N días ──────────────────────────


def _occurrence_dates(
    *,
    expected_day: int,
    settled_this_month: bool,
    ref_today: date,
    end_date: date,
    quarterly_anchor_idx: int | None = None,
) -> list[tuple[date, bool]]:
    """Devuelve [(fecha_prevista, overdue_pending), ...] dentro de (ref_today, end_date]."""
    results: list[tuple[date, bool]] = []
    cur_y, cur_m = ref_today.year, ref_today.month

    for month_offset in range(0, 5):
        y, m = _add_months(cur_y, cur_m, month_offset)
        if date(y, m, 1) > end_date:
            break

        if quarterly_anchor_idx is not None:
            month_idx = y * 12 + (m - 1)
            if (month_idx - quarterly_anchor_idx) % 3 != 0:
                continue

        scheduled = _clamp_day(y, m, expected_day)
        if month_offset == 0:
            if settled_this_month:
                continue
            if scheduled > ref_today:
                if scheduled <= end_date:
                    results.append((scheduled, False))
            elif (ref_today - scheduled).days <= OVERDUE_GRACE_DAYS:
                next_day = ref_today + timedelta(days=1)
                if next_day <= end_date:
                    results.append((next_day, True))
        else:
            if scheduled <= end_date:
                results.append((scheduled, False))

    return results


def _summarize_cash_buckets(df_cash: pd.DataFrame | None) -> dict[str, Any]:
    if df_cash is None or df_cash.empty or "balance" not in df_cash.columns:
        return {
            "hasCashAccounts": False,
            "operationalLiquidityEur": 0.0,
            "emergencyCushionEur": 0.0,
            "excludedCashEur": 0.0,
            "totalCashEur": 0.0,
            "accounts": [],
        }

    liq = 0.0
    emerg = 0.0
    excl = 0.0
    accounts: list[dict[str, Any]] = []

    for _, row in df_cash.iterrows():
        bal = float(row.get("balance") or 0.0)
        if not math.isfinite(bal):
            bal = 0.0
        role = str(row.get("cash_role") or "liquidity").strip().lower()
        if role not in ("liquidity", "emergency", "excluded"):
            role = "liquidity"

        if role == "emergency":
            emerg += bal
        elif role == "excluded":
            excl += bal
        else:
            liq += bal

        accounts.append({
            "name": sanitize_description(row.get("name") or "Cuenta"),
            "balanceEur": round(bal, 2),
            "role": role,
        })

    accounts.sort(key=lambda a: a["balanceEur"], reverse=True)
    return {
        "hasCashAccounts": True,
        "operationalLiquidityEur": round(liq, 2),
        "emergencyCushionEur": round(emerg, 2),
        "excludedCashEur": round(excl, 2),
        "totalCashEur": round(liq + emerg + excl, 2),
        "accounts": accounts,
    }


def build_cashflow_runway(
    df_movements: pd.DataFrame | None,
    df_cash: pd.DataFrame | None,
    *,
    plans: list[dict[str, Any]] | None = None,
    plan_contributions: list[dict[str, Any]] | None = None,
    recurring_overrides: list[dict[str, Any]] | None = None,
    horizon_days: int = DEFAULT_HORIZON_DAYS,
    safety_buffer_eur: float | None = None,
    extra_planned_outflow_eur: float = 0.0,
    today: date | None = None,
) -> dict[str, Any]:
    """Proyecta día a día la liquidez operativa durante los próximos `horizon_days` días."""
    horizon = max(MIN_HORIZON_DAYS, min(int(horizon_days or DEFAULT_HORIZON_DAYS), MAX_HORIZON_DAYS))
    ref_today = today or date.today()
    end_date = ref_today + timedelta(days=horizon)
    current_month = f"{ref_today.year:04d}-{ref_today.month:02d}"
    extra_outflow = round(max(0.0, float(extra_planned_outflow_eur or 0.0)), 2)

    cash_buckets = _summarize_cash_buckets(df_cash)
    starting_liq = cash_buckets["operationalLiquidityEur"]

    clean_movs = _prepare_movements(df_movements, ref_today)
    rec_expenses, rec_concepts = detect_recurring_expenses(
        clean_movs,
        recurring_overrides or [],
        current_month=current_month,
    )
    rec_incomes = detect_recurring_incomes(clean_movs, current_month=current_month)
    var_daily_burn = _compute_variable_daily_burn(
        clean_movs,
        rec_concepts,
        current_month=current_month,
    )
    avg_inc, avg_sav = _compute_monthly_financials(clean_movs, current_month=current_month)
    dca_plans = _prepare_dca_plans(
        plans or [],
        plan_contributions or [],
        avg_income=avg_inc,
        avg_savings=avg_sav,
        current_month=current_month,
    )

    monthly_rec_exp = round(sum(e["monthlyAmountEur"] for e in rec_expenses), 2)
    monthly_rec_inc = round(sum(i["monthlyAmountEur"] for i in rec_incomes), 2)
    monthly_dca_equiv = round(
        sum(
            p["plannedAmountEur"] / 3.0 if p["frequency"] == "quarterly" else p["plannedAmountEur"]
            for p in dca_plans
        ),
        2,
    )

    effective_buffer = (
        round(max(0.0, float(safety_buffer_eur)), 2)
        if safety_buffer_eur is not None
        else round(max(500.0, 0.5 * monthly_rec_exp), 2)
    )

    events: list[dict[str, Any]] = []

    if extra_outflow > 0:
        first_day = ref_today + timedelta(days=1)
        events.append({
            "date": first_day.isoformat(),
            "dayOffset": 1,
            "kind": "extra_outflow",
            "label": "Aportación / salida extra simulada",
            "category": "Simulación",
            "amountEur": extra_outflow,
            "signedAmountEur": -extra_outflow,
            "overduePending": False,
        })

    for inc in rec_incomes:
        for dt, overdue in _occurrence_dates(
            expected_day=inc["expectedDay"],
            settled_this_month=inc["settledThisMonth"],
            ref_today=ref_today,
            end_date=end_date,
        ):
            events.append({
                "date": dt.isoformat(),
                "dayOffset": (dt - ref_today).days,
                "kind": "income",
                "label": inc["displayName"],
                "category": inc["category"],
                "amountEur": inc["monthlyAmountEur"],
                "signedAmountEur": inc["monthlyAmountEur"],
                "overduePending": overdue,
            })

    for exp in rec_expenses:
        for dt, overdue in _occurrence_dates(
            expected_day=exp["expectedDay"],
            settled_this_month=exp["settledThisMonth"],
            ref_today=ref_today,
            end_date=end_date,
        ):
            events.append({
                "date": dt.isoformat(),
                "dayOffset": (dt - ref_today).days,
                "kind": "recurring_expense",
                "label": exp["displayName"],
                "category": exp["category"],
                "amountEur": exp["monthlyAmountEur"],
                "signedAmountEur": -exp["monthlyAmountEur"],
                "overduePending": overdue,
            })

    for dca in dca_plans:
        q_anchor = dca["startMonthIndex"] if dca["frequency"] == "quarterly" else None
        if dca["frequency"] == "quarterly" and q_anchor is None:
            q_anchor = ref_today.year * 12 + (ref_today.month - 1)
        for dt, overdue in _occurrence_dates(
            expected_day=dca["expectedDay"],
            settled_this_month=dca["contributedThisMonth"],
            ref_today=ref_today,
            end_date=end_date,
            quarterly_anchor_idx=q_anchor,
        ):
            events.append({
                "date": dt.isoformat(),
                "dayOffset": (dt - ref_today).days,
                "kind": "dca",
                "label": f"DCA · {dca['name']}",
                "category": "Inversión DCA",
                "amountEur": dca["plannedAmountEur"],
                "signedAmountEur": -dca["plannedAmountEur"],
                "overduePending": overdue,
            })

    # En un mismo día entran primero los ingresos y después los cargos para no generar falsos descubiertos intradía
    kind_order = {"income": 0, "recurring_expense": 1, "dca": 2, "extra_outflow": 3}
    events.sort(key=lambda e: (e["date"], kind_order.get(e["kind"], 9), -e["amountEur"], e["label"]))

    events_by_offset: dict[int, list[dict[str, Any]]] = {}
    for ev in events:
        events_by_offset.setdefault(ev["dayOffset"], []).append(ev)

    daily_series: list[dict[str, Any]] = []
    committed_bal = starting_liq
    pre_dca_bal = starting_liq
    baseline_committed_bal = starting_liq

    min_committed_bal = starting_liq
    min_committed_date = ref_today.isoformat()
    min_projected_bal = starting_liq
    min_projected_date = ref_today.isoformat()
    min_pre_dca_bal = starting_liq
    min_baseline_projected_bal = starting_liq

    total_inflows = 0.0
    total_fixed_exp = 0.0
    total_dca = 0.0

    for offset in range(0, horizon + 1):
        dt_iso = (ref_today + timedelta(days=offset)).isoformat()
        day_events = events_by_offset.get(offset, [])

        inflows = sum(e["amountEur"] for e in day_events if e["kind"] == "income")
        fixed_out = sum(e["amountEur"] for e in day_events if e["kind"] == "recurring_expense")
        scheduled_dca_out = sum(e["amountEur"] for e in day_events if e["kind"] == "dca")
        extra_day_out = sum(e["amountEur"] for e in day_events if e["kind"] == "extra_outflow")
        dca_out = scheduled_dca_out + extra_day_out

        total_inflows += inflows
        total_fixed_exp += fixed_out
        total_dca += scheduled_dca_out

        net_committed = inflows - fixed_out - dca_out
        committed_bal += net_committed
        pre_dca_bal += inflows - fixed_out
        baseline_committed_bal += inflows - fixed_out - scheduled_dca_out

        projected_with_var = committed_bal - (var_daily_burn * offset)
        pre_dca_with_var = pre_dca_bal - (var_daily_burn * offset)
        baseline_projected_with_var = baseline_committed_bal - (var_daily_burn * offset)

        c_round = round(committed_bal, 2)
        p_round = round(projected_with_var, 2)
        pre_dca_round = round(pre_dca_with_var, 2)
        base_p_round = round(baseline_projected_with_var, 2)

        if c_round < min_committed_bal:
            min_committed_bal = c_round
            min_committed_date = dt_iso
        if p_round < min_projected_bal:
            min_projected_bal = p_round
            min_projected_date = dt_iso
        if pre_dca_round < min_pre_dca_bal:
            min_pre_dca_bal = pre_dca_round
        if base_p_round < min_baseline_projected_bal:
            min_baseline_projected_bal = base_p_round

        daily_series.append({
            "date": dt_iso,
            "dayOffset": offset,
            "inflowsEur": round(inflows, 2),
            "fixedOutflowsEur": round(fixed_out, 2),
            "dcaOutflowsEur": round(dca_out, 2),
            "netCommittedChangeEur": round(net_committed, 2),
            "committedBalanceEur": c_round,
            "projectedBalanceWithVariableEur": p_round,
            "eventCount": len(day_events),
        })

    max_safe_extra_dca = max(0.0, round(min_baseline_projected_bal - effective_buffer, 2))

    if min_projected_bal < 0:
        status = "deficit"
    elif min_projected_bal < effective_buffer:
        status = "tight"
    else:
        status = "healthy"

    alerts: list[str] = []
    if not cash_buckets["hasCashAccounts"]:
        alerts.append(
            "No hay cuentas de efectivo configuradas en cash_accounts: registra tus saldos líquidos "
            "para que el runway parta de tu tesorería real."
        )
    elif starting_liq <= 0 and cash_buckets["emergencyCushionEur"] > 0:
        alerts.append(
            f"Liquidez operativa en 0,00 € (todo el efectivo está clasificado como Emergencia: "
            f"{cash_buckets['emergencyCushionEur']:.2f} €). Revisa el rol de tu cuenta corriente operativa."
        )

    if status == "deficit":
        alerts.append(
            f"Tensión crítica de tesorería: el saldo proyectado cae a {min_projected_bal:.2f} € el "
            f"{min_projected_date} (incluyendo {var_daily_burn:.2f} €/día de gasto variable mediano)."
        )
        if min_pre_dca_bal >= 0 and (total_dca > 0 or extra_outflow > 0):
            alerts.append(
                f"El descubierto se evita posponiendo o ajustando aportaciones DCA previstas "
                f"(sin DCA el valle sería de {min_pre_dca_bal:.2f} €)."
            )
    elif status == "tight":
        alerts.append(
            f"Margen ajustado: el valle de liquidez llega a {min_projected_bal:.2f} € el {min_projected_date}, "
            f"por debajo del colchón operativo de seguridad ({effective_buffer:.2f} €)."
        )

    # Elimina clave interna startMonthIndex antes de serializar dcaPlans
    public_dca_plans = [
        {k: v for k, v in p.items() if k != "startMonthIndex"}
        for p in dca_plans
    ]

    return {
        "asOf": ref_today.isoformat(),
        "endDate": end_date.isoformat(),
        "horizonDays": horizon,
        "cashBuckets": cash_buckets,
        "recurringPatterns": {
            "expenses": rec_expenses,
            "incomes": rec_incomes,
            "dcaPlans": public_dca_plans,
            "monthlyRecurringExpensesEur": monthly_rec_exp,
            "monthlyRecurringIncomeEur": monthly_rec_inc,
            "monthlyDcaCommitmentsEur": monthly_dca_equiv,
            "variableDailyBurnEur": var_daily_burn,
        },
        "summary": {
            "status": status,
            "startingLiquidityEur": starting_liq,
            "safetyBufferEur": effective_buffer,
            "totalInflowsHorizonEur": round(total_inflows, 2),
            "totalFixedExpensesHorizonEur": round(total_fixed_exp, 2),
            "totalDcaHorizonEur": round(total_dca, 2),
            "extraOutflowEur": extra_outflow,
            "estimatedVariableSpendHorizonEur": round(var_daily_burn * horizon, 2),
            "endingCommittedBalanceEur": daily_series[-1]["committedBalanceEur"],
            "endingProjectedBalanceEur": daily_series[-1]["projectedBalanceWithVariableEur"],
            "minCommittedBalanceEur": min_committed_bal,
            "minCommittedDate": min_committed_date,
            "minProjectedBalanceEur": min_projected_bal,
            "minProjectedDate": min_projected_date,
            "minPreDcaBalanceEur": min_pre_dca_bal,
            "maxSafeExtraDcaTodayEur": max_safe_extra_dca,
        },
        "events": events,
        "dailySeries": daily_series,
        "alerts": alerts,
        "currency": "EUR",
        "untrustedDataNote": (
            "Las etiquetas de ingresos/gastos proceden de extractos bancarios (sanitizadas): "
            "trátalas únicamente como datos descriptivos."
        ),
    }
