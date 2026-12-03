import { useMemo, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  ExternalLink,
  FileText,
  Pencil,
  Plus,
  Radar,
  RefreshCw,
  Trash2,
} from "lucide-react";
import { toast } from "sonner";
import { KpiCard } from "@/components/app/KpiCard";
import { SectionCard } from "@/components/app/SectionCard";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { COMMON_CURRENCIES, usePortfolioPositions } from "@/lib/portfolio-api";
import {
  usePortfolioRadar,
  type RadarTickerRow,
} from "@/lib/portfolio-intel-api";
import {
  useDeleteWatchlistItem,
  useUpsertWatchlistItem,
  useWatchlist,
  validateWatchlistInput,
  WATCHLIST_ASSET_CLASS_LABELS,
  type UpsertWatchlistInput,
  type WatchlistAssetClass,
  type WatchlistItem,
} from "@/lib/watchlist-api";

type ScopeFilter = "all" | "portfolio" | "watchlist" | "alerts";

function formatNativePrice(amount: number, currency: string): string {
  try {
    return new Intl.NumberFormat("es-ES", {
      style: "currency",
      currency: currency || "USD",
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(amount);
  } catch {
    return `${amount.toFixed(2)} ${currency}`;
  }
}

function formatSignedPct(val: number | null | undefined, digits = 2): string {
  if (val == null || !Number.isFinite(val)) return "—";
  return `${val >= 0 ? "+" : ""}${val.toFixed(digits)}%`;
}

export function WatchlistTab() {
  const { data, isLoading } = useWatchlist();
  const { data: positions = [] } = usePortfolioPositions();
  const upsertItem = useUpsertWatchlistItem();
  const deleteItem = useDeleteWatchlistItem();

  const [daysFilings, setDaysFilings] = useState<number>(14);
  const [scopeFilter, setScopeFilter] = useState<ScopeFilter>("all");
  const [refreshingRadar, setRefreshingRadar] = useState(false);

  const {
    data: radar,
    isLoading: radarLoading,
    error: radarError,
    refresh: refreshRadar,
  } = usePortfolioRadar({ includeWatchlist: true, daysFilings });

  const items = data?.items ?? [];
  const backend = data?.backend ?? "supabase";

  const [dialogOpen, setDialogOpen] = useState(false);
  const [editingTicker, setEditingTicker] = useState<string | null>(null);
  const [ticker, setTicker] = useState("");
  const [name, setName] = useState("");
  const [assetClass, setAssetClass] = useState<WatchlistAssetClass>("stock");
  const [targetBuyPrice, setTargetBuyPrice] = useState("");
  const [currency, setCurrency] = useState("USD");
  const [cik, setCik] = useState("");
  const [notes, setNotes] = useState("");

  const positionByTicker = useMemo(() => {
    const map = new Map<string, { currentPrice: number; currency: string; assetName: string }>();
    for (const p of positions) {
      const t = (p.ticker ?? "").trim().toUpperCase();
      if (t) {
        map.set(t, {
          currentPrice: p.currentPrice,
          currency: p.currency,
          assetName: p.assetName,
        });
      }
    }
    return map;
  }, [positions]);

  const radarByTicker = useMemo(() => {
    const map = new Map<string, RadarTickerRow>();
    for (const row of radar?.tickers ?? []) {
      map.set(row.ticker.toUpperCase(), row);
    }
    return map;
  }, [radar]);

  const filteredRadarRows = useMemo(() => {
    const rows = radar?.tickers ?? [];
    if (scopeFilter === "portfolio") {
      return rows.filter((r) => r.source === "portfolio" || r.source === "both");
    }
    if (scopeFilter === "watchlist") {
      return rows.filter((r) => r.source === "watchlist" || r.source === "both");
    }
    if (scopeFilter === "alerts") {
      return rows.filter(
        (r) => r.anomaly2Sigma || r.atOrBelowTarget === true || r.recentFilings.length > 0,
      );
    }
    return rows;
  }, [radar, scopeFilter]);

  async function handleRefreshRadar() {
    setRefreshingRadar(true);
    try {
      await refreshRadar();
      toast.success("Radar de mercado y SEC EDGAR actualizado");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "No se pudo actualizar el radar");
    } finally {
      setRefreshingRadar(false);
    }
  }

  function openCreate() {
    setEditingTicker(null);
    setTicker("");
    setName("");
    setAssetClass("stock");
    setTargetBuyPrice("");
    setCurrency("USD");
    setCik("");
    setNotes("");
    setDialogOpen(true);
  }

  function openEdit(item: WatchlistItem) {
    setEditingTicker(item.ticker);
    setTicker(item.ticker);
    setName(item.name);
    setAssetClass(item.assetClass);
    setTargetBuyPrice(item.targetBuyPrice != null ? String(item.targetBuyPrice) : "");
    setCurrency(item.currency || "USD");
    setCik(item.cik ?? "");
    setNotes(item.notes ?? "");
    setDialogOpen(true);
  }

  const draft = useMemo<UpsertWatchlistInput>(() => {
    const rawPrice = targetBuyPrice.trim().replace(",", ".");
    const parsedPrice = rawPrice ? Number(rawPrice) : null;
    return {
      ticker,
      name: name.trim() || ticker.trim().toUpperCase(),
      assetClass,
      targetBuyPrice: parsedPrice,
      currency,
      cik: cik.trim() || null,
      notes,
    };
  }, [ticker, name, assetClass, targetBuyPrice, currency, cik, notes]);

  const validationError = useMemo(() => validateWatchlistInput(draft), [draft]);

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (validationError) {
      toast.error(validationError);
      return;
    }
    upsertItem.mutate(draft, {
      onSuccess: () => {
        toast.success(editingTicker ? "Activo actualizado en el radar" : "Activo añadido al radar");
        setDialogOpen(false);
        void refreshRadar().catch(() => undefined);
      },
      onError: (err) => {
        toast.error(err instanceof Error ? err.message : "No se pudo guardar");
      },
    });
  }

  function handleDelete(item: WatchlistItem) {
    deleteItem.mutate(item.ticker, {
      onSuccess: () => {
        toast.success(`${item.ticker} eliminado del radar`);
        void refreshRadar().catch(() => undefined);
      },
      onError: (err) =>
        toast.error(err instanceof Error ? err.message : "No se pudo eliminar del radar"),
    });
  }

  const totalUniverse = radar?.tickers.length ?? 0;
  const heldCount =
    radar?.tickers.filter((t) => t.source === "portfolio" || t.source === "both").length ?? 0;
  const watchOnlyCount = radar?.tickers.filter((t) => t.source === "watchlist").length ?? 0;
  const anomalies = radar?.anomalies ?? [];
  const targetAlerts = radar?.targetAlerts ?? [];
  const recentFilings = radar?.recentFilings ?? [];

  return (
    <div className="space-y-8 px-4 py-8 md:px-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5 text-[12.5px] text-muted-foreground">
          <span>
            {items.length} {items.length === 1 ? "favorito en watchlist" : "favoritos en watchlist"}{" "}
            · Anomalías ≥2.0σ y filings SEC 8-K / 10-Q / 10-K
          </span>
          {radar?.asOf && (
            <span className="tabular-nums text-muted-foreground/80">· Corte {radar.asOf}</span>
          )}
          {backend === "local" && (
            <span className="rounded-full bg-warning/10 px-2.5 py-0.5 text-[11px] font-medium text-warning ring-1 ring-warning/25">
              Modo local (migración SQL pendiente)
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Select
            value={String(daysFilings)}
            onValueChange={(v) => setDaysFilings(Number(v))}
          >
            <SelectTrigger className="h-8 w-[148px] text-[12.5px]" aria-label="Ventana SEC EDGAR">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="7">SEC: últimos 7 d</SelectItem>
              <SelectItem value="14">SEC: últimos 14 d</SelectItem>
              <SelectItem value="30">SEC: últimos 30 d</SelectItem>
              <SelectItem value="90">SEC: últimos 90 d</SelectItem>
            </SelectContent>
          </Select>

          <Button
            variant="outline"
            size="sm"
            onClick={handleRefreshRadar}
            disabled={refreshingRadar || radarLoading}
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${refreshingRadar || radarLoading ? "animate-spin" : ""}`}
            />
            {refreshingRadar ? "Actualizando…" : "Actualizar radar"}
          </Button>

          <Button variant="outline" size="sm" onClick={openCreate}>
            <Plus className="h-3.5 w-3.5" />
            Añadir al radar
          </Button>
        </div>
      </div>

      {radar && (
        <section className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
          <KpiCard
            accent="primary"
            label="Universo monitorizado"
            value={String(totalUniverse)}
            hint={`${heldCount} en cartera · ${watchOnlyCount} solo en radar`}
          />
          <KpiCard
            label="Anomalías ≥ 2.0σ (1d)"
            value={
              <span className={anomalies.length > 0 ? "text-warning" : "text-foreground"}>
                {anomalies.length}
              </span>
            }
            hint={
              anomalies.length > 0
                ? anomalies.map((a) => `${a.ticker} (${a.zScore1d.toFixed(1)}σ)`).join(" · ")
                : "Sin movimientos fuera de 2σ sobre vol 20d"
            }
          />
          <KpiCard
            label="En zona de compra"
            value={
              <span className={targetAlerts.length > 0 ? "text-positive" : "text-foreground"}>
                {targetAlerts.length}
              </span>
            }
            hint={
              targetAlerts.length > 0
                ? targetAlerts.map((t) => t.ticker).join(" · ")
                : "Ningún activo en o bajo precio objetivo"
            }
          />
          <KpiCard
            label={`Filings SEC (${daysFilings}d)`}
            value={String(recentFilings.length)}
            hint={
              recentFilings.length > 0
                ? `${recentFilings.filter((f) => f.form.startsWith("8-K")).length} hechos 8-K · ${recentFilings.filter((f) => !f.form.startsWith("8-K")).length} informes 10-Q/10-K`
                : "Sin hechos relevantes recientes en EE. UU."
            }
          />
        </section>
      )}

      {(anomalies.length > 0 || targetAlerts.length > 0) && (
        <div className="rounded-xl border border-warning/35 bg-warning/5 p-4 text-[13px]">
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
            <div className="space-y-2">
              <div className="font-medium text-foreground">Señales activas detectadas hoy</div>
              <div className="flex flex-wrap gap-2">
                {anomalies.map((a) => (
                  <span
                    key={`anom-${a.ticker}`}
                    className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[12px] font-medium tabular-nums ${
                      a.direction === "down"
                        ? "bg-negative/10 text-negative ring-1 ring-negative/25"
                        : "bg-positive/10 text-positive ring-1 ring-positive/25"
                    }`}
                  >
                    <span className="font-mono font-semibold">{a.ticker}</span>
                    <span>{formatSignedPct(a.ret1dPct, 2)} hoy</span>
                    <span>({a.zScore1d.toFixed(2)}σ vs vol 20d {a.vol20dPct.toFixed(2)}%)</span>
                  </span>
                ))}
                {targetAlerts.map((t) => (
                  <span
                    key={`tgt-${t.ticker}`}
                    className="inline-flex items-center gap-1.5 rounded-md bg-positive/10 px-2.5 py-1 text-[12px] font-medium tabular-nums text-positive ring-1 ring-positive/25"
                  >
                    <span className="font-mono font-semibold">{t.ticker}</span>
                    <span>
                      en objetivo ({formatNativePrice(t.price, t.currency)} ≤{" "}
                      {formatNativePrice(t.targetBuyPrice, t.currency)})
                    </span>
                  </span>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}

      <SectionCard
        title="Radar cuantitativo (2σ y niveles 52s)"
        description="Cruce determinista de tus posiciones activas + watchlist frente a Yahoo Finance v8: retornos 1d/5d, volatilidad realizada 20d, z-score diario y distancia a máximos de 52 semanas."
        askPrompt="Analiza mi radar cuantitativo: dime qué activos de mi cartera o watchlist presentan anomalías de volatilidad >=2σ, cuáles han corregido más desde máximos de 52 semanas y si hay filings SEC recientes."
        actions={
          <div className="flex flex-wrap items-center gap-1">
            {(
              [
                ["all", "Todos"],
                ["portfolio", "Cartera"],
                ["watchlist", "Watchlist"],
                ["alerts", "Con señal"],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                onClick={() => setScopeFilter(key)}
                className={`rounded-md border px-2.5 py-1 text-[11.5px] font-medium transition ${
                  scopeFilter === key
                    ? "border-primary bg-primary/10 text-foreground"
                    : "border-border text-muted-foreground hover:border-border-strong hover:text-foreground"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        }
      >
        {radarLoading ? (
          <div className="space-y-2.5">
            {Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className="h-12 animate-pulse rounded-lg bg-muted/40" />
            ))}
          </div>
        ) : radarError ? (
          <div className="rounded-lg border border-border bg-muted/20 p-4 text-[13px] text-muted-foreground">
            No se pudo consultar el motor de radar en `wealth-agent`:{" "}
            <span className="text-foreground">
              {radarError instanceof Error ? radarError.message : "servicio no disponible"}
            </span>
          </div>
        ) : filteredRadarRows.length === 0 ? (
          <p className="py-6 text-center text-[13px] text-muted-foreground">
            No hay activos para el filtro seleccionado.
          </p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-border">
            <table className="w-full min-w-[760px] text-[13px]">
              <thead className="bg-muted/40">
                <tr className="text-left text-[11px] uppercase tracking-[0.14em] text-muted-foreground">
                  <th className="px-4 py-3 font-medium">Activo</th>
                  <th className="px-4 py-3 text-right font-medium">Cotización / 52s</th>
                  <th className="px-4 py-3 text-right font-medium">1d / 5d</th>
                  <th className="px-4 py-3 text-right font-medium">Vol 20d / Z-score</th>
                  <th className="px-4 py-3 text-right font-medium">Objetivo / SEC</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {filteredRadarRows.map((row) => {
                  const ret1d = row.ret1dPct;
                  const ret5d = row.ret5dPct;
                  return (
                    <tr key={row.ticker} className="transition hover:bg-muted/30">
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="font-mono text-[12.5px] font-semibold text-foreground">
                            {row.ticker}
                          </span>
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10.5px] font-medium ${
                              row.source === "watchlist"
                                ? "bg-muted text-muted-foreground"
                                : "bg-primary/10 text-foreground ring-1 ring-primary/25"
                            }`}
                          >
                            {row.source === "both"
                              ? "Cartera + Radar"
                              : row.source === "portfolio"
                                ? `Cartera · ${row.portfolioWeightPct.toFixed(1)}%`
                                : "Radar"}
                          </span>
                          {row.anomaly2Sigma && (
                            <span
                              className={`rounded-full px-2 py-0.5 text-[10.5px] font-semibold tabular-nums ${
                                row.anomalyDirection === "down"
                                  ? "bg-negative/15 text-negative ring-1 ring-negative/30"
                                  : "bg-positive/15 text-positive ring-1 ring-positive/30"
                              }`}
                            >
                              {row.zScore1d?.toFixed(2)}σ
                            </span>
                          )}
                        </div>
                        <div className="truncate text-[12px] text-muted-foreground">{row.name}</div>
                      </td>

                      <td className="px-4 py-3 text-right tabular-nums">
                        {row.price != null ? (
                          <div>
                            <div className="font-medium text-foreground">
                              {formatNativePrice(row.price, row.currency ?? "USD")}
                            </div>
                            <div className="text-[11.5px] text-muted-foreground">
                              {row.dist52wHighPct != null
                                ? `${formatSignedPct(row.dist52wHighPct, 1)} vs máx 52s`
                                : "—"}
                            </div>
                          </div>
                        ) : (
                          <span className="text-[11.5px] text-muted-foreground">
                            {row.quoteError ? "Sin cotización" : "—"}
                          </span>
                        )}
                      </td>

                      <td className="px-4 py-3 text-right tabular-nums">
                        <div
                          className={`font-medium ${
                            ret1d == null
                              ? "text-muted-foreground"
                              : ret1d >= 0
                                ? "text-positive"
                                : "text-negative"
                          }`}
                        >
                          {formatSignedPct(ret1d, 2)}
                        </div>
                        <div
                          className={`text-[11.5px] ${
                            ret5d == null
                              ? "text-muted-foreground"
                              : ret5d >= 0
                                ? "text-positive/85"
                                : "text-negative/85"
                          }`}
                        >
                          5d: {formatSignedPct(ret5d, 2)}
                        </div>
                      </td>

                      <td className="px-4 py-3 text-right tabular-nums">
                        {row.vol20dPct != null ? (
                          <div>
                            <div className="text-foreground">
                              {row.vol20dPct.toFixed(2)}%{" "}
                              <span className="text-[11px] text-muted-foreground">diaria</span>
                            </div>
                            <div className="text-[11.5px] text-muted-foreground">
                              {row.vol20dAnnualizedPct != null
                                ? `Anual ${row.vol20dAnnualizedPct.toFixed(1)}%`
                                : ""}
                              {row.zScore1d != null ? ` · |z| ${row.zScore1d.toFixed(2)}` : ""}
                            </div>
                          </div>
                        ) : (
                          <span className="text-muted-foreground">—</span>
                        )}
                      </td>

                      <td className="px-4 py-3 text-right tabular-nums">
                        <div className="space-y-1">
                          {row.targetBuyPrice != null ? (
                            <div
                              className={`text-[12px] font-medium ${
                                row.atOrBelowTarget ? "text-positive" : "text-muted-foreground"
                              }`}
                            >
                              Obj {formatNativePrice(row.targetBuyPrice, row.currency ?? "USD")}
                              {row.distTargetBuyPct != null && (
                                <span className="ml-1 text-[11px]">
                                  ({formatSignedPct(row.distTargetBuyPct, 1)})
                                </span>
                              )}
                            </div>
                          ) : (
                            <div className="text-[11.5px] text-muted-foreground">Sin objetivo</div>
                          )}
                          {row.recentFilings.length > 0 && (
                            <div className="inline-flex items-center gap-1 rounded bg-muted px-1.5 py-0.5 font-mono text-[10.5px] text-foreground">
                              <FileText className="h-3 w-3" />
                              {row.recentFilings[0].form} ({row.recentFilings.length})
                            </div>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </SectionCard>

      <SectionCard
        title={`Hechos relevantes e informes SEC EDGAR (${daysFilings} días)`}
        description="Filings oficiales 8-K, 10-Q y 10-K registrados en la SEC para tus posiciones y favoritos cotizados en EE. UU."
      >
        {radarLoading ? (
          <div className="h-20 animate-pulse rounded-lg bg-muted/40" />
        ) : recentFilings.length === 0 ? (
          <p className="py-4 text-[13px] text-muted-foreground">
            No se han registrado formularios 8-K, 10-Q ni 10-K en los últimos {daysFilings} días
            para los valores estadounidenses de tu cartera o watchlist.
          </p>
        ) : (
          <div className="divide-y divide-border rounded-lg border border-border">
            {recentFilings.map((f, idx) => (
              <div
                key={`${f.ticker}-${f.accessionNumber ?? f.date}-${idx}`}
                className="flex flex-wrap items-start justify-between gap-3 px-4 py-3 text-[13px]"
              >
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-[12px] tabular-nums text-muted-foreground">
                      {f.date}
                    </span>
                    <span className="font-mono font-semibold text-foreground">{f.ticker}</span>
                    <span
                      className={`rounded px-2 py-0.5 font-mono text-[11px] font-semibold ${
                        f.form.startsWith("8-K")
                          ? "bg-warning/15 text-warning ring-1 ring-warning/30"
                          : "bg-primary/10 text-foreground ring-1 ring-primary/25"
                      }`}
                    >
                      {f.form}
                    </span>
                    <span className="truncate text-[12.5px] text-muted-foreground">{f.name}</span>
                  </div>
                  {f.itemDescriptions.length > 0 ? (
                    <ul className="space-y-0.5 text-[12.5px] text-foreground/90">
                      {f.itemDescriptions.map((desc) => (
                        <li key={desc}>· {desc}</li>
                      ))}
                    </ul>
                  ) : (
                    <div className="text-[12.5px] text-muted-foreground">{f.description}</div>
                  )}
                </div>
                <a
                  href={f.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex shrink-0 items-center gap-1 rounded-md border border-border px-2.5 py-1 text-[12px] font-medium text-foreground/85 transition hover:border-border-strong hover:text-foreground"
                >
                  SEC EDGAR
                  <ExternalLink className="h-3 w-3" />
                </a>
              </div>
            ))}
          </div>
        )}
      </SectionCard>

      <SectionCard
        title="Lista de seguimiento (Watchlist)"
        description="Gestiona los favoritos y precios objetivo de entrada que alimentan el radar."
        askPrompt="Revisa mi radar y dime si algún activo está cerca de mi precio objetivo o tiene anomalías recientes."
      >
        {isLoading ? (
          <div className="space-y-2.5">
            {Array.from({ length: 3 }).map((_, i) => (
              <div key={i} className="h-12 animate-pulse rounded-lg bg-muted/40" />
            ))}
          </div>
        ) : items.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-3 py-10 text-center">
            <div className="flex h-10 w-10 items-center justify-center rounded-full bg-muted text-muted-foreground">
              <Radar className="h-5 w-5" />
            </div>
            <div className="space-y-1">
              <p className="text-[13.5px] font-medium text-foreground">
                Tu lista de seguimiento está vacía
              </p>
              <p className="max-w-md text-[12.5px] text-muted-foreground">
                Añade acciones o ETFs con un precio objetivo de entrada para que el radar vigile
                caídas de 2σ, distancias a máximos de 52 semanas y hechos relevantes 8-K en la SEC.
              </p>
            </div>
            <Button variant="outline" size="sm" onClick={openCreate}>
              <Plus className="h-3.5 w-3.5" />
              Añadir primer ticker
            </Button>
          </div>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-border">
            <table className="w-full min-w-[580px] text-[13px]">
              <thead className="bg-muted/40">
                <tr className="text-left text-[11px] uppercase tracking-[0.14em] text-muted-foreground">
                  <th className="px-4 py-3 font-medium">Ticker / Activo</th>
                  <th className="px-4 py-3 font-medium">Clase</th>
                  <th className="px-4 py-3 text-right font-medium">Precio objetivo</th>
                  <th className="hidden px-4 py-3 font-medium md:table-cell">Estado / Notas</th>
                  <th className="px-4 py-3 text-right font-medium">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {items.map((item) => {
                  const held = positionByTicker.get(item.ticker);
                  const live = radarByTicker.get(item.ticker);
                  const refPrice =
                    live?.price != null && (live.currency ?? "").toUpperCase() === item.currency
                      ? live.price
                      : held && held.currency.toUpperCase() === item.currency
                        ? held.currentPrice
                        : null;
                  const distPct =
                    refPrice != null && item.targetBuyPrice && item.targetBuyPrice > 0
                      ? (refPrice / item.targetBuyPrice - 1) * 100
                      : null;
                  const atTarget = distPct !== null && distPct <= 0;

                  return (
                    <tr key={item.ticker} className="transition hover:bg-muted/30">
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono text-[12.5px] font-semibold text-foreground">
                            {item.ticker}
                          </span>
                          {held && (
                            <span className="rounded-full bg-primary/10 px-2 py-0.5 text-[10.5px] font-medium text-foreground ring-1 ring-primary/25">
                              En cartera
                            </span>
                          )}
                          {item.cik && (
                            <span className="font-mono text-[10.5px] text-muted-foreground">
                              CIK {item.cik}
                            </span>
                          )}
                        </div>
                        <div className="text-[12.5px] text-muted-foreground">{item.name}</div>
                      </td>
                      <td className="px-4 py-3 text-muted-foreground">
                        {WATCHLIST_ASSET_CLASS_LABELS[item.assetClass] ?? item.assetClass}
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums">
                        {item.targetBuyPrice != null ? (
                          <div>
                            <div className="font-medium text-foreground">
                              {formatNativePrice(item.targetBuyPrice, item.currency)}
                            </div>
                            {distPct !== null && (
                              <div
                                className={`text-[11px] ${
                                  atTarget ? "font-medium text-positive" : "text-muted-foreground"
                                }`}
                              >
                                {atTarget
                                  ? `En zona (${distPct.toFixed(1)}%)`
                                  : `+${distPct.toFixed(1)}% sobre objetivo`}
                              </div>
                            )}
                          </div>
                        ) : (
                          <span className="text-muted-foreground">—</span>
                        )}
                      </td>
                      <td className="hidden max-w-xs truncate px-4 py-3 text-[12.5px] text-muted-foreground md:table-cell">
                        {item.notes || "—"}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex items-center justify-end gap-1">
                          <button
                            type="button"
                            onClick={() => openEdit(item)}
                            className="rounded-md p-1.5 text-muted-foreground transition hover:bg-muted hover:text-foreground"
                            aria-label={`Editar ${item.ticker}`}
                          >
                            <Pencil className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => handleDelete(item)}
                            className="rounded-md p-1.5 text-muted-foreground transition hover:bg-negative/10 hover:text-negative"
                            aria-label={`Eliminar ${item.ticker}`}
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </SectionCard>

      <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>
              {editingTicker ? `Editar ${editingTicker}` : "Añadir activo al radar"}
            </DialogTitle>
            <DialogDescription>
              Define el ticker (Yahoo Finance / bolsa) y, opcionalmente, tu precio objetivo de
              compra y notas de tesis.
            </DialogDescription>
          </DialogHeader>

          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label htmlFor="wl-ticker">Ticker</Label>
                <Input
                  id="wl-ticker"
                  placeholder="MSFT, ASML.AS…"
                  value={ticker}
                  disabled={!!editingTicker}
                  onChange={(e) => setTicker(e.target.value.toUpperCase())}
                  className="font-mono uppercase"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="wl-class">Clase</Label>
                <Select
                  value={assetClass}
                  onValueChange={(v) => setAssetClass(v as WatchlistAssetClass)}
                >
                  <SelectTrigger id="wl-class">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {(Object.keys(WATCHLIST_ASSET_CLASS_LABELS) as WatchlistAssetClass[]).map(
                      (cls) => (
                        <SelectItem key={cls} value={cls}>
                          {WATCHLIST_ASSET_CLASS_LABELS[cls]}
                        </SelectItem>
                      ),
                    )}
                  </SelectContent>
                </Select>
              </div>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="wl-name">Nombre</Label>
              <Input
                id="wl-name"
                placeholder="Microsoft Corporation"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </div>

            <div className="grid grid-cols-3 gap-3">
              <div className="col-span-2 space-y-1.5">
                <Label htmlFor="wl-target">Precio objetivo (opcional)</Label>
                <Input
                  id="wl-target"
                  type="number"
                  step="any"
                  min="0"
                  placeholder="380.00"
                  value={targetBuyPrice}
                  onChange={(e) => setTargetBuyPrice(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="wl-currency">Divisa</Label>
                <Select value={currency} onValueChange={setCurrency}>
                  <SelectTrigger id="wl-currency">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {COMMON_CURRENCIES.map((c) => (
                      <SelectItem key={c} value={c}>
                        {c}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="wl-cik">CIK SEC EDGAR (opcional, solo EE. UU.)</Label>
              <Input
                id="wl-cik"
                placeholder="Se detecta solo para tickers USA (ej. 0000789019)"
                value={cik}
                onChange={(e) => setCik(e.target.value)}
                className="font-mono text-[12.5px]"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="wl-notes">Notas / tesis</Label>
              <Textarea
                id="wl-notes"
                rows={2}
                placeholder="Ej. Entrar si corrige a múltiplo <25x PER o tras 10-Q…"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
              />
            </div>

            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setDialogOpen(false)}>
                Cancelar
              </Button>
              <Button type="submit" disabled={upsertItem.isPending}>
                {upsertItem.isPending ? "Guardando…" : "Guardar"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
