import { useMemo, useState, type FormEvent } from "react";
import { Pencil, Plus, Radar, Trash2 } from "lucide-react";
import { toast } from "sonner";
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
  useDeleteWatchlistItem,
  useUpsertWatchlistItem,
  useWatchlist,
  validateWatchlistInput,
  WATCHLIST_ASSET_CLASS_LABELS,
  type UpsertWatchlistInput,
  type WatchlistAssetClass,
  type WatchlistItem,
} from "@/lib/watchlist-api";

function formatTargetPrice(amount: number, currency: string): string {
  try {
    return new Intl.NumberFormat("es-ES", {
      style: "currency",
      currency,
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(amount);
  } catch {
    return `${amount.toFixed(2)} ${currency}`;
  }
}

export function WatchlistTab() {
  const { data, isLoading } = useWatchlist();
  const { data: positions = [] } = usePortfolioPositions();
  const upsertItem = useUpsertWatchlistItem();
  const deleteItem = useDeleteWatchlistItem();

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
      },
      onError: (err) => {
        toast.error(err instanceof Error ? err.message : "No se pudo guardar");
      },
    });
  }

  function handleDelete(item: WatchlistItem) {
    deleteItem.mutate(item.ticker, {
      onSuccess: () => toast.success(`${item.ticker} eliminado del radar`),
      onError: (err) =>
        toast.error(err instanceof Error ? err.message : "No se pudo eliminar del radar"),
    });
  }

  return (
    <div className="space-y-8 px-4 py-8 md:px-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5 text-[12.5px] text-muted-foreground">
          <span>
            {items.length} {items.length === 1 ? "activo en seguimiento" : "activos en seguimiento"}{" "}
            · Vigila niveles de entrada y filings SEC 8-K / 10-Q / 10-K
          </span>
          {backend === "local" && (
            <span className="rounded-full bg-warning/10 px-2.5 py-0.5 text-[11px] font-medium text-warning ring-1 ring-warning/25">
              Modo local (migración SQL pendiente)
            </span>
          )}
        </div>

        <Button variant="outline" size="sm" onClick={openCreate}>
          <Plus className="h-3.5 w-3.5" />
          Añadir al radar
        </Button>
      </div>

      <SectionCard
        title="En el radar (Watchlist)"
        description="Favoritos acotados para tu radar de mercado y alertas regulatorias SEC EDGAR sin ruido externo."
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
                  const sameCurrency = held && held.currency.toUpperCase() === item.currency;
                  const distPct =
                    sameCurrency && item.targetBuyPrice && item.targetBuyPrice > 0
                      ? (held.currentPrice / item.targetBuyPrice - 1) * 100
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
                              {formatTargetPrice(item.targetBuyPrice, item.currency)}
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
