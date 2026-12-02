"""Watchlist ("En el radar") + Radar determinista de Mercado y SEC EDGAR (8-K / 10-Q / 10-K).

Acotado estrictamente a los activos reales de la cartera del usuario (portfolio_positions)
más sus favoritos en seguimiento (watchlist_items en Supabase, con fallback transparente
en ~/.config/wealth-os/watchlist.json cuando la migración remota aún no se ha aplicado).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import json
import logging
import math
import os
import re
import time
from typing import Any

import httpx
import pandas as pd

logger = logging.getLogger(__name__)

WATCHLIST_ASSET_CLASSES = ("stock", "etf", "crypto", "fund", "bond", "gold", "other")

YH_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart"
YH_SEARCH_URL = "https://query1.finance.yahoo.com/v1/finance/search"
YH_HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)"}

SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik10}.json"
SEC_ARCHIVES_BASE = "https://www.sec.gov/Archives/edgar/data"
SEC_FORMS = frozenset({"8-K", "8-K/A", "10-Q", "10-Q/A", "10-K", "10-K/A"})
SEC_CACHE_TTL_SECONDS = 7 * 86400
HTTP_TIMEOUT_SECONDS = 6.0

NON_US_SUFFIXES = (
    ".AS", ".DE", ".L", ".MC", ".PA", ".MI", ".SW", ".BR", ".LS", ".VI",
    ".ST", ".OL", ".HE", ".CO", ".TO", ".V", ".AX", ".HK", ".T", ".KS",
    "-USD", "-EUR", "-GBP",
)

SEC_8K_ITEMS: dict[str, str] = {
    "1.01": "Entrada en acuerdo definitivo material",
    "1.02": "Terminación de acuerdo definitivo material",
    "1.03": "Quiebra o administración judicial",
    "1.05": "Incidente material de ciberseguridad",
    "2.01": "Adquisición o disposición significativa de activos",
    "2.02": "Resultados operativos y situación financiera",
    "2.03": "Creación de obligación financiera directa u off-balance",
    "2.04": "Eventos que aceleran o incrementan obligaciones financieras",
    "2.05": "Costes asociados a salida de actividades o reestructuración",
    "2.06": "Deterioro material de activos (impairment)",
    "3.01": "Aviso de exclusión de cotización o incumplimiento de reglas bursátiles",
    "3.02": "Venta no registrada de valores de renta variable",
    "3.03": "Modificación material de derechos de accionistas",
    "4.01": "Cambio en el auditor certificador",
    "4.02": "No fiabilidad de estados financieros publicados previamente (restatement)",
    "5.01": "Cambio de control de la sociedad",
    "5.02": "Salida o nombramiento de directivos clave o consejeros",
    "5.03": "Modificación de estatutos sociales o cambio de ejercicio fiscal",
    "5.07": "Sometimiento de asuntos a votación de accionistas",
    "7.01": "Divulgación bajo Regulation FD",
    "8.01": "Otros eventos relevantes",
    "9.01": "Estados financieros y anexos (exhibits)",
}


def watchlist_path() -> Path:
    override = os.getenv("WEALTH_WATCHLIST_PATH")
    if override:
        return Path(override)
    return Path.home() / ".config" / "wealth-os" / "watchlist.json"


def sec_cache_path() -> Path:
    override = os.getenv("WEALTH_SEC_CACHE_PATH")
    if override:
        return Path(override)
    return Path.home() / ".cache" / "wealth-os" / "sec_company_tickers.json"


def sec_headers() -> dict[str, str]:
    ua = os.getenv(
        "WEALTH_SEC_USER_AGENT",
        "WealthOS/1.0 (Personal Portfolio Radar; contact@wealth-os.app)",
    )
    return {"User-Agent": ua, "Accept": "application/json"}


# ─── Normalización y Watchlist (Supabase + fallback JSON local) ───────────────


def normalize_ticker(ticker: str) -> str:
    cleaned = (ticker or "").strip().upper()
    if not cleaned:
        raise ValueError("Indica un ticker válido")
    if len(cleaned) > 20 or not re.match(r"^[A-Z0-9.\-^=]+$", cleaned):
        raise ValueError(f"Ticker no válido: {ticker!r}")
    return cleaned


def normalize_cik(cik: str | int | None) -> str | None:
    if cik is None:
        return None
    raw = str(cik).strip()
    if not raw:
        return None
    if not re.match(r"^\d{1,10}$", raw):
        raise ValueError(f"CIK no válido (debe contener entre 1 y 10 dígitos): {cik!r}")
    return f"{int(raw):010d}"


def _clean_item(raw: dict[str, Any], source: str) -> dict[str, Any]:
    ticker = normalize_ticker(str(raw.get("ticker") or ""))
    asset_class = str(raw.get("asset_class") or "stock").strip().lower()
    if asset_class not in WATCHLIST_ASSET_CLASSES:
        asset_class = "other"
    tbp = raw.get("target_buy_price")
    target_price = round(float(tbp), 4) if tbp is not None and str(tbp) != "" else None
    currency = str(raw.get("currency") or "USD").strip().upper()
    if not re.match(r"^[A-Z]{3}$", currency):
        currency = "USD"
    cik_val = None
    if raw.get("cik"):
        try:
            cik_val = normalize_cik(raw.get("cik"))
        except ValueError:
            cik_val = None
    notes = str(raw.get("notes") or "").strip() or None
    return {
        "ticker": ticker,
        "name": (str(raw.get("name") or "").strip() or ticker)[:120],
        "assetClass": asset_class,
        "targetBuyPrice": target_price,
        "currency": currency,
        "notes": notes[:500] if notes else None,
        "cik": cik_val,
        "source": source,
    }


def _read_local_watchlist(path: Path | None = None) -> list[dict[str, Any]]:
    target = path or watchlist_path()
    if not target.is_file():
        return []
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
        rows = payload.get("items", payload) if isinstance(payload, dict) else payload
        if not isinstance(rows, list):
            return []
        cleaned = []
        for r in rows:
            if isinstance(r, dict) and r.get("ticker"):
                try:
                    cleaned.append(_clean_item(r, source="local_json"))
                except ValueError:
                    continue
        return cleaned
    except (OSError, json.JSONDecodeError):
        logger.warning("No se pudo leer watchlist local en %s", target, exc_info=True)
        return []


def _write_local_watchlist(items: list[dict[str, Any]], path: Path | None = None) -> None:
    target = path or watchlist_path()
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    serialized_rows = [
        {
            "ticker": it["ticker"],
            "name": it["name"],
            "asset_class": it["assetClass"],
            "target_buy_price": it["targetBuyPrice"],
            "currency": it.get("currency") or "USD",
            "notes": it.get("notes"),
            "cik": it.get("cik"),
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        for it in sorted(items, key=lambda x: x["ticker"])
    ]
    content = json.dumps({"items": serialized_rows}, ensure_ascii=False, indent=2) + "\n"
    tmp_path = target.with_suffix(".json.tmp")
    with open(tmp_path, "w", encoding="utf-8", opener=lambda p, f: os.open(p, f, 0o600)) as fh:
        fh.write(content)
    os.replace(tmp_path, target)


def _is_missing_supabase_schema(exc: Exception) -> bool:
    text = f"{exc} {getattr(exc, 'message', '')} {getattr(exc, 'code', '')}".lower()
    markers = (
        "watchlist_items",
        "mcp_upsert_watchlist_item",
        "mcp_delete_watchlist_item",
        "pgrst205",
        "pgrst202",
        "42p01",
        "42883",
        "could not find the table",
        "could not find the function",
        "does not exist",
    )
    return any(m in text for m in markers)


def load_watchlist(
    client: Any = None,
    owner_id: str | None = None,
    *,
    local_path: Path | None = None,
) -> dict[str, Any]:
    """Lee la watchlist combinando Supabase (si la tabla existe) y el fallback JSON local."""
    by_ticker: dict[str, dict[str, Any]] = {}
    supabase_ok = False

    if client is not None and owner_id:
        try:
            rows = (
                client.table("watchlist_items")
                .select("ticker, name, asset_class, target_buy_price, currency, notes, cik")
                .eq("user_id", owner_id)
                .order("ticker")
                .execute()
                .data
            ) or []
            supabase_ok = True
            for r in rows:
                try:
                    item = _clean_item(r, source="supabase")
                    by_ticker[item["ticker"]] = item
                except ValueError:
                    continue
        except Exception as exc:  # noqa: BLE001
            if not _is_missing_supabase_schema(exc):
                logger.warning("Fallo consultando watchlist_items en Supabase; usando fallback local", exc_info=True)

    for local_item in _read_local_watchlist(local_path):
        if local_item["ticker"] not in by_ticker:
            by_ticker[local_item["ticker"]] = local_item

    items = sorted(by_ticker.values(), key=lambda x: x["ticker"])
    return {
        "items": items,
        "count": len(items),
        "backend": "supabase" if supabase_ok else "local_json",
    }


def upsert_watchlist(
    client: Any = None,
    owner_id: str | None = None,
    *,
    ticker: str,
    name: str | None = None,
    asset_class: str = "stock",
    target_buy_price: float | None = None,
    currency: str = "USD",
    notes: str | None = None,
    cik: str | None = None,
    allow_supabase_write: bool = False,
    local_path: Path | None = None,
) -> dict[str, Any]:
    """Crea o actualiza un activo en la watchlist (Supabase si está disponible, o JSON local)."""
    norm_ticker = normalize_ticker(ticker)
    norm_class = (asset_class or "stock").strip().lower()
    if norm_class not in WATCHLIST_ASSET_CLASSES:
        raise ValueError(f"asset_class debe ser uno de: {', '.join(WATCHLIST_ASSET_CLASSES)}")
    if target_buy_price is not None and float(target_buy_price) <= 0:
        raise ValueError("target_buy_price debe ser mayor que 0")
    norm_currency = (currency or "USD").strip().upper()
    if not re.match(r"^[A-Z]{3}$", norm_currency):
        raise ValueError(f"Divisa no válida: {currency!r}")
    norm_cik = normalize_cik(cik)

    if client is not None and owner_id and allow_supabase_write:
        try:
            rpc_res = (
                client.rpc(
                    "mcp_upsert_watchlist_item",
                    {
                        "p_owner": owner_id,
                        "p_ticker": norm_ticker,
                        "p_name": (name or "").strip() or norm_ticker,
                        "p_asset_class": norm_class,
                        "p_target_buy_price": float(target_buy_price) if target_buy_price is not None else None,
                        "p_currency": norm_currency,
                        "p_notes": notes,
                        "p_cik": norm_cik,
                        "p_confirm": True,
                    },
                )
                .execute()
                .data
            )
            if isinstance(rpc_res, dict) and rpc_res.get("applied"):
                after = rpc_res.get("after") or {
                    "ticker": norm_ticker,
                    "name": name or norm_ticker,
                    "asset_class": norm_class,
                    "target_buy_price": target_buy_price,
                    "currency": norm_currency,
                    "notes": notes,
                    "cik": norm_cik,
                }
                local_items = [it for it in _read_local_watchlist(local_path) if it["ticker"] != norm_ticker]
                if (local_path or watchlist_path()).is_file():
                    _write_local_watchlist(local_items, local_path)
                return {
                    "applied": True,
                    "backend": "supabase",
                    "item": _clean_item(after, source="supabase"),
                }
        except Exception as exc:  # noqa: BLE001
            if not _is_missing_supabase_schema(exc):
                logger.warning("RPC mcp_upsert_watchlist_item no disponible; guardando en JSON local", exc_info=True)

    local_items = _read_local_watchlist(local_path)
    existing = next((it for it in local_items if it["ticker"] == norm_ticker), None)
    merged = _clean_item(
        {
            "ticker": norm_ticker,
            "name": (name or "").strip() or (existing["name"] if existing else norm_ticker),
            "asset_class": norm_class if asset_class else (existing["assetClass"] if existing else "stock"),
            "target_buy_price": target_buy_price,
            "currency": norm_currency,
            "notes": notes if notes is not None else (existing.get("notes") if existing else None),
            "cik": norm_cik or (existing.get("cik") if existing else None),
        },
        source="local_json",
    )
    updated_list = [it for it in local_items if it["ticker"] != norm_ticker] + [merged]
    _write_local_watchlist(updated_list, local_path)
    return {
        "applied": True,
        "backend": "local_json",
        "item": merged,
    }


def remove_watchlist(
    client: Any = None,
    owner_id: str | None = None,
    *,
    ticker: str,
    allow_supabase_write: bool = False,
    local_path: Path | None = None,
) -> dict[str, Any]:
    """Elimina un ticker de la watchlist en Supabase y/o en el archivo JSON local."""
    norm_ticker = normalize_ticker(ticker)
    removed_supabase = False
    removed_local = False

    if client is not None and owner_id and allow_supabase_write:
        try:
            rpc_res = (
                client.rpc(
                    "mcp_delete_watchlist_item",
                    {"p_owner": owner_id, "p_ticker": norm_ticker, "p_confirm": True},
                )
                .execute()
                .data
            )
            removed_supabase = bool(isinstance(rpc_res, dict) and rpc_res.get("applied"))
        except Exception as exc:  # noqa: BLE001
            if not _is_missing_supabase_schema(exc) and "no existe" not in str(exc).lower():
                logger.warning("No se pudo borrar de Supabase watchlist; probando JSON local", exc_info=True)

    local_items = _read_local_watchlist(local_path)
    remaining = [it for it in local_items if it["ticker"] != norm_ticker]
    if len(remaining) < len(local_items):
        _write_local_watchlist(remaining, local_path)
        removed_local = True

    if not removed_supabase and not removed_local:
        raise ValueError(f"El ticker '{norm_ticker}' no está en la watchlist")

    return {
        "applied": True,
        "removed": norm_ticker,
        "backend": "supabase" if removed_supabase else "local_json",
    }


# ─── Cálculo determinista de métricas de mercado (Yahoo Finance v8) ───────────


def compute_price_metrics(
    closes: list[float],
    *,
    current_price: float | None = None,
    high_52w: float | None = None,
    currency: str = "USD",
    target_buy_price: float | None = None,
) -> dict[str, Any]:
    """Calcula retornos 1d/5d, volatilidad realizada 20d, z-score diario y distancias."""
    clean_closes = [float(c) for c in closes if c is not None and math.isfinite(float(c)) and float(c) > 0]
    if not clean_closes and (current_price is None or current_price <= 0):
        raise ValueError("Sin cierres válidos para calcular métricas")

    price = float(current_price) if current_price is not None and current_price > 0 else clean_closes[-1]
    series = clean_closes if clean_closes else [price]

    ret_1d = (series[-1] / series[-2] - 1.0) if len(series) >= 2 and series[-2] > 0 else None
    ret_5d = (series[-1] / series[-6] - 1.0) if len(series) >= 6 and series[-6] > 0 else None

    daily_returns = [
        (series[i] / series[i - 1]) - 1.0
        for i in range(1, len(series))
        if series[i - 1] > 0
    ]
    vol_window = daily_returns[-20:]
    vol_20d: float | None = None
    if len(vol_window) >= 5:
        # Volatilidad realizada diaria estándar (estimador RMS sin deriva, consistente con |ret_1d| / vol_20d)
        vol_20d = math.sqrt(sum(r * r for r in vol_window) / len(vol_window))

    z_score_1d: float | None = None
    if ret_1d is not None and vol_20d is not None:
        if vol_20d > 1e-12:
            z_score_1d = round(abs(ret_1d) / vol_20d, 2)
        else:
            z_score_1d = 0.0 if abs(ret_1d) <= 1e-12 else None

    anomaly_2sigma = bool(z_score_1d is not None and z_score_1d >= 2.0)
    anomaly_direction = None
    if anomaly_2sigma and ret_1d is not None and ret_1d != 0:
        anomaly_direction = "up" if ret_1d > 0 else "down"

    candidates_52w = [price]
    if series:
        candidates_52w.append(max(series[-252:]))
    if high_52w is not None and high_52w > 0:
        candidates_52w.append(float(high_52w))
    effective_high_52w = max(candidates_52w)
    dist_52w_high_pct = round(((price / effective_high_52w) - 1.0) * 100, 2) if effective_high_52w > 0 else None

    dist_target_pct = None
    at_or_below_target = None
    if target_buy_price is not None and target_buy_price > 0:
        dist_target_pct = round(((price / float(target_buy_price)) - 1.0) * 100, 2)
        at_or_below_target = bool(price <= float(target_buy_price))

    return {
        "price": round(price, 4),
        "currency": (currency or "USD").upper(),
        "ret1dPct": round(ret_1d * 100, 2) if ret_1d is not None else None,
        "ret5dPct": round(ret_5d * 100, 2) if ret_5d is not None else None,
        "vol20dPct": round(vol_20d * 100, 2) if vol_20d is not None else None,
        "vol20dAnnualizedPct": round(vol_20d * math.sqrt(252) * 100, 2) if vol_20d is not None else None,
        "zScore1d": z_score_1d,
        "anomaly2Sigma": anomaly_2sigma,
        "anomalyDirection": anomaly_direction,
        "high52w": round(effective_high_52w, 4),
        "dist52wHighPct": dist_52w_high_pct,
        "targetBuyPrice": round(float(target_buy_price), 4) if target_buy_price else None,
        "distTargetBuyPct": dist_target_pct,
        "atOrBelowTarget": at_or_below_target,
    }


def _resolve_yahoo_search(http_client: httpx.Client, query: str) -> str | None:
    resp = http_client.get(YH_SEARCH_URL, params={"q": query, "quotesCount": 5}, headers=YH_HEADERS)
    resp.raise_for_status()
    quotes = (resp.json() or {}).get("quotes") or []
    for q in quotes:
        sym = (q.get("symbol") or "").strip()
        if sym:
            return sym
    return None


def _candidate_yahoo_symbols(ticker: str, isin: str | None, asset_class: str | None) -> list[str]:
    candidates: list[str] = []
    t = (ticker or "").strip().upper()
    if t:
        if (asset_class or "").lower() == "crypto" and "-" not in t and "." not in t:
            candidates.append(f"{t}-USD")
        candidates.append(t)
        if "." in t and not t.endswith(NON_US_SUFFIXES):
            candidates.append(t.replace(".", "-"))
    return list(dict.fromkeys(candidates))


def fetch_yahoo_metrics(
    http_client: httpx.Client,
    *,
    ticker: str,
    isin: str | None = None,
    asset_class: str | None = None,
    target_buy_price: float | None = None,
) -> dict[str, Any]:
    """Obtiene la serie diaria 1y de Yahoo Finance v8 y devuelve las métricas deterministas."""
    symbols = _candidate_yahoo_symbols(ticker, isin, asset_class)
    last_error: str | None = None

    def _try_chart(sym: str) -> dict[str, Any] | None:
        nonlocal last_error
        url = f"{YH_CHART_URL}/{ sym }"
        resp = http_client.get(url, params={"range": "1y", "interval": "1d"}, headers=YH_HEADERS)
        if resp.status_code == 404:
            last_error = f"HTTP 404 para {sym}"
            return None
        resp.raise_for_status()
        payload = resp.json() or {}
        result = ((payload.get("chart") or {}).get("result") or [None])[0]
        if not result:
            err_desc = ((payload.get("chart") or {}).get("error") or {}).get("description") or "respuesta vacía"
            last_error = err_desc
            return None
        meta = result.get("meta") or {}
        quote_list = ((result.get("indicators") or {}).get("quote") or [{}])[0]
        raw_closes = quote_list.get("close") or []
        raw_highs = [float(h) for h in (quote_list.get("high") or []) if h is not None and float(h) > 0]
        meta_52w = meta.get("fiftyTwoWeekHigh")
        high_52w = max([v for v in [meta_52w, max(raw_highs) if raw_highs else None] if v is not None and float(v) > 0], default=None)
        metrics = compute_price_metrics(
            raw_closes,
            current_price=meta.get("regularMarketPrice"),
            high_52w=high_52w,
            currency=meta.get("currency") or "USD",
            target_buy_price=target_buy_price,
        )
        metrics["yahooSymbol"] = meta.get("symbol") or sym
        return metrics

    for sym in symbols:
        data = _try_chart(sym)
        if data is not None:
            return data

    # Fallback por ISIN o búsqueda de símbolo (p. ej. ETF europeo guardado como "IWDA" sin sufijo)
    for query in [q for q in (isin, ticker) if q]:
        resolved = _resolve_yahoo_search(http_client, query)
        if resolved and resolved not in symbols:
            data = _try_chart(resolved)
            if data is not None:
                return data

    raise LookupError(last_error or f"No se encontró cotización en Yahoo Finance para {ticker or isin}")


# ─── SEC EDGAR (company_tickers.json cacheado + CIK submissions) ──────────────


def _parse_sec_tickers_payload(payload: Any) -> dict[str, dict[str, str]]:
    """Convierte company_tickers.json de la SEC en {TICKER: {'cik': '0000320193', 'title': ...}}."""
    entries = payload.values() if isinstance(payload, dict) else (payload if isinstance(payload, list) else [])
    mapping: dict[str, dict[str, str]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        t = str(entry.get("ticker") or "").strip().upper()
        cik_raw = entry.get("cik_str") if entry.get("cik_str") is not None else entry.get("cik")
        if not t or cik_raw is None:
            continue
        try:
            cik10 = normalize_cik(cik_raw)
        except ValueError:
            continue
        if cik10:
            mapping[t] = {"cik": cik10, "title": str(entry.get("title") or "").strip()}
    return mapping


def load_sec_ticker_map(
    http_client: httpx.Client,
    *,
    cache_file: Path | None = None,
    now_ts: float | None = None,
) -> dict[str, dict[str, str]]:
    """Carga el mapa Ticker→CIK de la SEC usando caché en disco con TTL de 7 días."""
    target = cache_file or sec_cache_path()
    current_ts = time.time() if now_ts is None else now_ts

    if target.is_file():
        try:
            age = current_ts - target.stat().st_mtime
            if age < SEC_CACHE_TTL_SECONDS:
                return _parse_sec_tickers_payload(json.loads(target.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            pass

    try:
        resp = http_client.get(SEC_TICKERS_URL, headers=sec_headers())
        resp.raise_for_status()
        payload = resp.json()
        try:
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with open(target, "w", encoding="utf-8", opener=lambda p, f: os.open(p, f, 0o600)) as fh:
                fh.write(json.dumps(payload))
        except OSError:
            logger.debug("No se pudo escribir la caché SEC en %s", target, exc_info=True)
        return _parse_sec_tickers_payload(payload)
    except Exception:  # noqa: BLE001
        logger.warning("Fallo descargando company_tickers.json de SEC; probando caché expirada", exc_info=True)
        if target.is_file():
            try:
                return _parse_sec_tickers_payload(json.loads(target.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                pass
        return {}


def resolve_sec_cik(
    ticker: str,
    *,
    explicit_cik: str | None,
    asset_class: str | None,
    sec_map: dict[str, dict[str, str]],
) -> str | None:
    """Devuelve el CIK de 10 dígitos si el activo cotiza en EE. UU. o tiene CIK explícito."""
    if explicit_cik:
        return normalize_cik(explicit_cik)
    if (asset_class or "").lower() in ("crypto", "bond", "gold", "fund", "broker_cash"):
        return None
    norm = (ticker or "").strip().upper()
    if not norm or norm.endswith(NON_US_SUFFIXES):
        return None
    if norm in sec_map:
        return sec_map[norm]["cik"]
    # Clases de acciones de EE. UU. tipo BRK.B → BRK-B en SEC EDGAR
    if re.match(r"^[A-Z]+\.[A-Z]$", norm):
        alt = norm.replace(".", "-")
        if alt in sec_map:
            return sec_map[alt]["cik"]
    return None


def parse_8k_items(raw_items: Any) -> tuple[list[str], list[str]]:
    if raw_items is None:
        return [], []
    if isinstance(raw_items, list):
        tokens = [str(x).strip() for x in raw_items if str(x).strip()]
    else:
        tokens = [tok.strip() for tok in str(raw_items).split(",") if tok.strip()]
    descriptions = [
        f"{code}: {SEC_8K_ITEMS[code]}" if code in SEC_8K_ITEMS else code
        for code in tokens
    ]
    return tokens, descriptions


def parse_sec_submissions(
    submissions_json: dict[str, Any],
    *,
    cik10: str,
    days_filings: int = 14,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """Extrae filings 8-K, 10-Q y 10-K de los últimos `days_filings` días."""
    ref_today = today or date.today()
    cutoff_iso = (ref_today - timedelta(days=max(0, int(days_filings)))).isoformat()
    recent = ((submissions_json.get("filings") or {}).get("recent")) or {}
    forms = recent.get("form") or []
    filing_dates = recent.get("filingDate") or []
    accessions = recent.get("accessionNumber") or []
    primary_docs = recent.get("primaryDocument") or []
    doc_descs = recent.get("primaryDocDescription") or []
    raw_items_col = recent.get("items") or []

    cik_numeric = str(int(cik10))
    results: list[dict[str, Any]] = []

    for idx, form in enumerate(forms):
        form_str = str(form or "").strip().upper()
        if form_str not in SEC_FORMS:
            continue
        fdate = str(filing_dates[idx] if idx < len(filing_dates) else "").strip()
        if not fdate or fdate < cutoff_iso:
            continue
        accession = str(accessions[idx] if idx < len(accessions) else "").strip()
        accession_clean = accession.replace("-", "")
        primary_doc = str(primary_docs[idx] if idx < len(primary_docs) else "").strip()
        doc_desc = str(doc_descs[idx] if idx < len(doc_descs) else "").strip()
        raw_items = raw_items_col[idx] if idx < len(raw_items_col) else ""
        items, item_descriptions = parse_8k_items(raw_items) if form_str.startswith("8-K") else ([], [])

        if accession_clean and primary_doc:
            url = f"{SEC_ARCHIVES_BASE}/{cik_numeric}/{accession_clean}/{primary_doc}"
        elif accession_clean:
            url = f"{SEC_ARCHIVES_BASE}/{cik_numeric}/{accession_clean}/{accession}-index.htm"
        else:
            url = f"https://www.sec.gov/edgar/browse/?CIK={cik10}"

        results.append({
            "date": fdate,
            "form": form_str,
            "accessionNumber": accession or None,
            "items": items,
            "itemDescriptions": item_descriptions,
            "description": doc_desc or form_str,
            "url": url,
        })

    results.sort(key=lambda r: r["date"], reverse=True)
    return results


def fetch_sec_filings(
    http_client: httpx.Client,
    *,
    cik10: str,
    days_filings: int = 14,
    today: date | None = None,
) -> list[dict[str, Any]]:
    url = SEC_SUBMISSIONS_URL.format(cik10=cik10)
    resp = http_client.get(url, headers=sec_headers())
    resp.raise_for_status()
    return parse_sec_submissions(resp.json() or {}, cik10=cik10, days_filings=days_filings, today=today)


# ─── Orquestador del Radar de Cartera + Watchlist ─────────────────────────────


def _collect_universe(
    df_portfolio: pd.DataFrame | None,
    watchlist_items: list[dict[str, Any]],
    *,
    include_watchlist: bool,
) -> list[dict[str, Any]]:
    """Une posiciones activas de cartera + favoritos de watchlist sin duplicar tickers."""
    by_key: dict[str, dict[str, Any]] = {}

    if df_portfolio is not None and not df_portfolio.empty:
        fx_series = (
            pd.to_numeric(df_portfolio["fx_to_eur"], errors="coerce").fillna(1.0)
            if "fx_to_eur" in df_portfolio.columns
            else pd.Series(1.0, index=df_portfolio.index)
        )
        total_eur = float(
            (
                pd.to_numeric(df_portfolio["quantity"], errors="coerce").fillna(0.0)
                * pd.to_numeric(df_portfolio["current_price"], errors="coerce").fillna(0.0)
                * fx_series
            ).sum()
        )

        for idx, row in df_portfolio.iterrows():
            asset_type = str(row.get("asset_type") or "other").strip().lower()
            if asset_type == "broker_cash":
                continue
            qty = float(row.get("quantity") or 0.0)
            if qty <= 0:
                continue
            ticker = str(row.get("ticker") or "").strip().upper()
            isin = str(row.get("isin") or "").strip().upper() or None
            if not ticker and not isin:
                continue
            key = ticker or f"ISIN:{isin}"
            val_eur = qty * float(row.get("current_price") or 0.0) * float(fx_series.loc[idx])
            weight_pct = round((val_eur / total_eur) * 100, 2) if total_eur > 0 else 0.0

            if key in by_key:
                by_key[key]["marketValueEur"] = round(by_key[key]["marketValueEur"] + val_eur, 2)
                by_key[key]["portfolioWeightPct"] = round(
                    (by_key[key]["marketValueEur"] / total_eur) * 100, 2
                ) if total_eur > 0 else 0.0
            else:
                by_key[key] = {
                    "key": key,
                    "ticker": ticker or isin,
                    "rawTicker": ticker,
                    "isin": isin,
                    "name": str(row.get("asset_name") or ticker or isin),
                    "assetClass": asset_type,
                    "source": "portfolio",
                    "marketValueEur": round(val_eur, 2),
                    "portfolioWeightPct": weight_pct,
                    "targetBuyPrice": None,
                    "notes": None,
                    "cik": None,
                }

    if include_watchlist:
        for w in watchlist_items:
            t = w["ticker"]
            if t in by_key:
                by_key[t]["source"] = "both"
                by_key[t]["targetBuyPrice"] = w.get("targetBuyPrice")
                by_key[t]["notes"] = w.get("notes")
                by_key[t]["cik"] = w.get("cik")
            else:
                by_key[t] = {
                    "key": t,
                    "ticker": t,
                    "rawTicker": t,
                    "isin": None,
                    "name": w.get("name") or t,
                    "assetClass": w.get("assetClass") or "stock",
                    "source": "watchlist",
                    "marketValueEur": 0.0,
                    "portfolioWeightPct": 0.0,
                    "targetBuyPrice": w.get("targetBuyPrice"),
                    "notes": w.get("notes"),
                    "cik": w.get("cik"),
                }

    # Ordena primero cartera por peso descendente, luego watchlist alfabético
    return sorted(
        by_key.values(),
        key=lambda item: (0 if item["source"] in ("portfolio", "both") else 1, -item["marketValueEur"], item["ticker"]),
    )


def get_portfolio_radar(
    df_portfolio: pd.DataFrame | None,
    *,
    client: Any = None,
    owner_id: str | None = None,
    include_watchlist: bool = True,
    days_filings: int = 14,
    http_client: httpx.Client | None = None,
    local_watchlist_path: Path | None = None,
    sec_tickers_cache_path: Path | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Radar determinista de cotizaciones, anomalías 2σ y filings SEC EDGAR (8-K/10-Q/10-K)."""
    days_filings = max(1, min(int(days_filings), 365))
    ref_today = today or date.today()

    wl_info = (
        load_watchlist(client, owner_id, local_path=local_watchlist_path)
        if include_watchlist
        else {"items": [], "backend": "excluded"}
    )
    universe = _collect_universe(df_portfolio, wl_info["items"], include_watchlist=include_watchlist)

    if not universe:
        return {
            "asOf": ref_today.isoformat(),
            "includeWatchlist": bool(include_watchlist),
            "daysFilings": days_filings,
            "watchlistBackend": wl_info["backend"],
            "tickers": [],
            "anomalies": [],
            "targetAlerts": [],
            "recentFilings": [],
            "note": "No hay activos con ticker/ISIN en cartera ni en la watchlist.",
        }

    own_http = http_client is None
    session = http_client or httpx.Client(timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=True)

    try:
        need_sec = any(
            u.get("cik") or (
                u.get("rawTicker")
                and not u["rawTicker"].endswith(NON_US_SUFFIXES)
                and u.get("assetClass") not in ("crypto", "bond", "gold", "fund", "broker_cash")
            )
            for u in universe
        )
        sec_map = (
            load_sec_ticker_map(session, cache_file=sec_tickers_cache_path)
            if need_sec
            else {}
        )

        tickers_out: list[dict[str, Any]] = []
        anomalies: list[dict[str, Any]] = []
        target_alerts: list[dict[str, Any]] = []
        all_filings: list[dict[str, Any]] = []

        for entry in universe:
            row_out: dict[str, Any] = {
                "ticker": entry["ticker"],
                "name": entry["name"],
                "assetClass": entry["assetClass"],
                "source": entry["source"],
                "portfolioWeightPct": entry["portfolioWeightPct"],
                "marketValueEur": entry["marketValueEur"],
            }
            if entry.get("notes"):
                row_out["watchlistNotes"] = entry["notes"]

            # a) Cotización, retornos 1d/5d, vol 20d, z-score y distancias
            try:
                metrics = fetch_yahoo_metrics(
                    session,
                    ticker=entry["rawTicker"],
                    isin=entry.get("isin"),
                    asset_class=entry.get("assetClass"),
                    target_buy_price=entry.get("targetBuyPrice"),
                )
                row_out.update(metrics)
                if metrics.get("anomaly2Sigma"):
                    anomalies.append({
                        "ticker": entry["ticker"],
                        "name": entry["name"],
                        "source": entry["source"],
                        "ret1dPct": metrics["ret1dPct"],
                        "vol20dPct": metrics["vol20dPct"],
                        "zScore1d": metrics["zScore1d"],
                        "direction": metrics["anomalyDirection"],
                    })
                if metrics.get("atOrBelowTarget") is True:
                    target_alerts.append({
                        "ticker": entry["ticker"],
                        "name": entry["name"],
                        "price": metrics["price"],
                        "currency": metrics["currency"],
                        "targetBuyPrice": metrics["targetBuyPrice"],
                        "distTargetBuyPct": metrics["distTargetBuyPct"],
                    })
            except Exception as exc:  # noqa: BLE001
                row_out["quoteError"] = str(exc)
                row_out["anomaly2Sigma"] = False

            # b) Filings SEC EDGAR (8-K, 10-Q, 10-K) para acciones/ETFs cotizados en EE. UU.
            cik10 = resolve_sec_cik(
                entry["rawTicker"],
                explicit_cik=entry.get("cik"),
                asset_class=entry.get("assetClass"),
                sec_map=sec_map,
            )
            row_out["secCik"] = cik10
            if cik10:
                try:
                    filings = fetch_sec_filings(
                        session,
                        cik10=cik10,
                        days_filings=days_filings,
                        today=ref_today,
                    )
                    row_out["recentFilings"] = filings
                    for f in filings:
                        all_filings.append({
                            "ticker": entry["ticker"],
                            "name": entry["name"],
                            "source": entry["source"],
                            **f,
                        })
                except Exception as exc:  # noqa: BLE001
                    row_out["recentFilings"] = []
                    row_out["secError"] = str(exc)
            else:
                row_out["recentFilings"] = []

            tickers_out.append(row_out)

        all_filings.sort(key=lambda f: (f["date"], f["ticker"]), reverse=True)

        return {
            "asOf": ref_today.isoformat(),
            "includeWatchlist": bool(include_watchlist),
            "daysFilings": days_filings,
            "watchlistBackend": wl_info["backend"],
            "tickers": tickers_out,
            "anomalies": anomalies,
            "targetAlerts": target_alerts,
            "recentFilings": all_filings,
        }
    finally:
        if own_http:
            session.close()
