import { useEffect, useMemo, useState } from "react";
import { AlertTriangle, ArrowRightLeft, CheckCircle2, ShieldAlert } from "lucide-react";
import { useMoney } from "@/components/app/CurrencyProvider";
import { SectionCard } from "@/components/app/SectionCard";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { AllocationSettings } from "@/lib/allocation";
import { useRebalanceProposal } from "@/lib/portfolio-intel-api";

type Props = {
  settings: AllocationSettings;
};

export function FifoRebalanceCard({ settings }: Props) {
  const money = useMoney();
  const [cashInput, setCashInput] = useState<string>("1000");
  const [priorGainInput, setPriorGainInput] = useState<string>("0");

  const parsedCash = useMemo(() => {
    const clean = cashInput.trim().replace(",", ".");
    if (clean === "") return null;
    const n = Number(clean);
    return Number.isFinite(n) && n >= 0 ? n : 0;
  }, [cashInput]);

  const parsedPriorGain = useMemo(() => {
    const clean = priorGainInput.trim().replace(",", ".");
    if (clean === "") return 0;
    const n = Number(clean);
    return Number.isFinite(n) && n >= 0 ? n : 0;
  }, [priorGainInput]);

  const [debouncedParams, setDebouncedParams] = useState({
    newCashEur: parsedCash,
    priorRealizedGainEur: parsedPriorGain,
  });

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedParams({
        newCashEur: parsedCash,
        priorRealizedGainEur: parsedPriorGain,
      });
    }, 250);
    return () => clearTimeout(timer);
  }, [parsedCash, parsedPriorGain]);

  const { data, isLoading, error } = useRebalanceProposal({
    newCashEur: debouncedParams.newCashEur,
    bandPct: settings.bandPts,
    priorRealizedGainEur: debouncedParams.priorRealizedGainEur,
  });

  const buyProposals = data?.contributionMode.buyProposals ?? [];
  const sellMode = data?.rebalanceSellMode;
  const sellProposals = sellMode?.sellProposals ?? [];
  const tlhCandidates = data?.taxLossHarvestCandidates ?? [];

  return (
    <SectionCard
      title="Simulador determinista de ejecución y fiscalidad FIFO (IRPF España)"
      description={`Órdenes sugeridas por activo para aportación sin vender (0 € fiscal) y simulación de ventas fuera de banda (±${settings.bandPts} pts) aplicando FIFO obligatorio (art. 37.2 LIRPF), escala del ahorro (19%–30%) y regla anti-aplicación de 2 meses (art. 33.5.f LIRPF).`}
      askPrompt="Ejecuta get_rebalance_proposal sobre mi cartera y explícame cómo repartir mi próxima aportación sin peaje fiscal y si tengo sobrepesos fuera de banda o pérdidas cosechables bajo FIFO español."
    >
      <div className="space-y-6">
        <div className="grid gap-4 rounded-lg border border-border bg-muted/20 p-4 sm:grid-cols-3">
          <div className="space-y-1.5">
            <Label htmlFor="fifo-new-cash" className="text-[12px] text-muted-foreground">
              Nueva aportación (€, vacío = suma planes DCA)
            </Label>
            <Input
              id="fifo-new-cash"
              type="number"
              min="0"
              step="any"
              placeholder="Automático (planes activos)"
              value={cashInput}
              onChange={(e) => setCashInput(e.target.value)}
              className="h-9 text-right text-[13px] tabular-nums"
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="fifo-prior-gain" className="text-[12px] text-muted-foreground">
              Plusvalías ya realizadas este año (€)
            </Label>
            <Input
              id="fifo-prior-gain"
              type="number"
              min="0"
              step="any"
              placeholder="0"
              value={priorGainInput}
              onChange={(e) => setPriorGainInput(e.target.value)}
              className="h-9 text-right text-[13px] tabular-nums"
            />
          </div>

          <div className="flex flex-col justify-end space-y-1 text-[12px] text-muted-foreground">
            <div>
              Banda activa:{" "}
              <span className="font-semibold tabular-nums text-foreground">
                ±{settings.bandPts} pts
              </span>
            </div>
            <div>
              Escala Base del Ahorro:{" "}
              <span className="tabular-nums text-foreground">19% · 21% · 23% · 27% · 30%</span>
            </div>
          </div>
        </div>

        {isLoading ? (
          <div className="space-y-3">
            <div className="h-20 animate-pulse rounded-lg bg-muted/40" />
            <div className="h-28 animate-pulse rounded-lg bg-muted/40" />
          </div>
        ) : error ? (
          <div className="rounded-lg border border-border bg-muted/20 p-4 text-[13px] text-muted-foreground">
            No se pudo obtener la simulación desde `wealth-agent`:{" "}
            <span className="text-foreground">
              {error instanceof Error ? error.message : "servicio no disponible"}
            </span>
          </div>
        ) : data ? (
          <>
            {data.contributionMode.emergencyWarning && (
              <div className="flex items-start gap-2.5 rounded-lg border border-warning/35 bg-warning/10 p-3.5 text-[12.5px]">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
                <span className="text-foreground">{data.contributionMode.emergencyWarning}</span>
              </div>
            )}

            {/* 1. Neteo solo compras */}
            <div className="space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="text-[13px] font-semibold text-foreground">
                  1. Colocación por posición sin vender (Neteo · coste fiscal 0,00 €)
                </h4>
                <span className="text-[12px] tabular-nums text-muted-foreground">
                  Aportación simulada: {money.format(data.contributionMode.newCashEur)}
                </span>
              </div>

              {buyProposals.length === 0 ? (
                <p className="rounded-lg border border-border px-4 py-3 text-[12.5px] text-muted-foreground">
                  Indica un importe mayor que 0 € para ver las participaciones estimadas por activo.
                </p>
              ) : (
                <div className="overflow-x-auto rounded-lg border border-border">
                  <table className="w-full min-w-[600px] text-[13px]">
                    <thead className="bg-muted/40">
                      <tr className="text-left text-[11px] uppercase tracking-[0.14em] text-muted-foreground">
                        <th className="px-3.5 py-2.5 font-medium">Tramo</th>
                        <th className="px-3.5 py-2.5 font-medium">Posición destino</th>
                        <th className="px-3.5 py-2.5 text-right font-medium">Importe compra</th>
                        <th className="px-3.5 py-2.5 text-right font-medium">Precio ref.</th>
                        <th className="px-3.5 py-2.5 text-right font-medium">Participaciones est.</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {buyProposals.map((b, idx) => (
                        <tr key={`${b.bucket}-${b.positionId ?? idx}`}>
                          <td className="px-3.5 py-2.5 font-medium text-foreground">
                            {b.bucketLabel}
                          </td>
                          <td className="px-3.5 py-2.5">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="text-foreground">{b.name}</span>
                              {(b.ticker || b.isin) && (
                                <span className="font-mono text-[11px] text-muted-foreground">
                                  {b.ticker ?? b.isin}
                                </span>
                              )}
                            </div>
                            {b.note && (
                              <div className="text-[11.5px] text-muted-foreground">{b.note}</div>
                            )}
                          </td>
                          <td className="px-3.5 py-2.5 text-right font-semibold tabular-nums text-foreground">
                            {money.format(b.amountEur)}
                          </td>
                          <td className="px-3.5 py-2.5 text-right tabular-nums text-muted-foreground">
                            {b.unitPriceEur != null ? money.format(b.unitPriceEur) : "—"}
                          </td>
                          <td className="px-3.5 py-2.5 text-right font-mono text-[12px] tabular-nums text-foreground">
                            {b.estimatedUnits != null ? b.estimatedUnits.toFixed(4) : "—"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            {/* 2. Ventas fuera de banda con impacto FIFO español */}
            <div className="space-y-3">
              <h4 className="text-[13px] font-semibold text-foreground">
                2. Rebalanceo por sobrepeso (&gt; +{data.bandPct} pts) · Lotes FIFO e IRPF
              </h4>

              {!sellMode?.hasOverweightBeyondBand ? (
                <div className="flex items-center gap-2.5 rounded-lg border border-positive/30 bg-positive/5 px-4 py-3 text-[13px]">
                  <CheckCircle2 className="h-4 w-4 shrink-0 text-positive" />
                  <span className="text-foreground">
                    Ningún tramo supera la banda superior (+{data.bandPct} pts). No es necesario
                    vender ni aflorar plusvalías para mantener el plan en banda.
                  </span>
                </div>
              ) : (
                <div className="space-y-4">
                  <div className="grid gap-3 rounded-lg border border-border bg-muted/20 p-3.5 text-[12.5px] sm:grid-cols-4">
                    <div>
                      <div className="text-muted-foreground">Venta bruta a objetivo</div>
                      <div className="font-semibold tabular-nums text-foreground">
                        {money.format(sellMode.summary.totalGrossSellEur)}
                      </div>
                    </div>
                    <div>
                      <div className="text-muted-foreground">Resultado neto FIFO</div>
                      <div
                        className={`font-semibold tabular-nums ${
                          sellMode.summary.totalNetRealizedGainLossEur >= 0
                            ? "text-positive"
                            : "text-negative"
                        }`}
                      >
                        {sellMode.summary.totalNetRealizedGainLossEur >= 0 ? "+" : ""}
                        {money.format(sellMode.summary.totalNetRealizedGainLossEur)}
                      </div>
                    </div>
                    <div>
                      <div className="text-muted-foreground">Peaje IRPF estimado</div>
                      <div className="font-semibold tabular-nums text-warning">
                        {money.format(sellMode.summary.totalEstimatedIrpfTaxEur)}
                      </div>
                    </div>
                    <div>
                      <div className="text-muted-foreground">Neto disponible post-IRPF</div>
                      <div className="font-semibold tabular-nums text-foreground">
                        {money.format(sellMode.summary.totalNetProceedsAfterTaxEur)}
                      </div>
                    </div>
                  </div>

                  {sellProposals.map((sell) => (
                    <div
                      key={sell.positionId}
                      className="space-y-3 rounded-lg border border-border p-4 text-[13px]"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div className="space-y-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-semibold text-foreground">{sell.name}</span>
                            {(sell.ticker || sell.isin) && (
                              <span className="font-mono text-[11.5px] text-muted-foreground">
                                {sell.ticker ?? sell.isin}
                              </span>
                            )}
                            {sell.bucketLabel && (
                              <span className="rounded-full bg-warning/10 px-2 py-0.5 text-[11px] font-medium text-warning ring-1 ring-warning/25">
                                {sell.bucketLabel}
                              </span>
                            )}
                            {sell.traspasoEligible && (
                              <span className="inline-flex items-center gap-1 rounded-full bg-positive/10 px-2 py-0.5 text-[11px] font-medium text-positive ring-1 ring-positive/25">
                                <ArrowRightLeft className="h-3 w-3" />
                                Traspasable (art. 94 LIRPF)
                              </span>
                            )}
                          </div>
                          <div className="text-[12px] tabular-nums text-muted-foreground">
                            Venta simulada: {money.format(sell.sellAmountEur)} (
                            {sell.totalUnitsSold.toFixed(4)} uds) · Coste FIFO:{" "}
                            {money.format(sell.totalCostBasisEur)}
                          </div>
                        </div>

                        <div className="text-right tabular-nums">
                          <div
                            className={`font-semibold ${
                              sell.netGainLossEur >= 0 ? "text-positive" : "text-negative"
                            }`}
                          >
                            {sell.netGainLossEur >= 0 ? "Plusvalía " : "Minusvalía "}
                            {sell.netGainLossEur >= 0 ? "+" : ""}
                            {money.format(sell.netGainLossEur)}
                          </div>
                          <div className="text-[12px] text-muted-foreground">
                            IRPF est.:{" "}
                            <span className="font-medium text-foreground">
                              {money.format(sell.estimatedIrpfTaxEur)}
                            </span>{" "}
                            ({sell.effectiveTaxRatePct.toFixed(2)}%)
                          </div>
                        </div>
                      </div>

                      {sell.traspasoNote && (
                        <div className="rounded-md bg-positive/5 px-3 py-2 text-[12px] text-foreground">
                          {sell.traspasoNote}
                        </div>
                      )}

                      {sell.fifoLots.length > 0 && (
                        <div className="overflow-x-auto rounded-md border border-border">
                          <table className="w-full min-w-[540px] text-[12px]">
                            <thead className="bg-muted/35 text-[10.5px] uppercase tracking-[0.12em] text-muted-foreground">
                              <tr>
                                <th className="px-3 py-2 text-left font-medium">Lote FIFO</th>
                                <th className="px-3 py-2 text-right font-medium">Antigüedad</th>
                                <th className="px-3 py-2 text-right font-medium">Uds vendidas</th>
                                <th className="px-3 py-2 text-right font-medium">Coste → Venta</th>
                                <th className="px-3 py-2 text-right font-medium">P&amp;L lote</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-border tabular-nums">
                              {sell.fifoLots.map((lot) => (
                                <tr key={`${lot.lotId}-${lot.purchaseDate}`}>
                                  <td className="px-3 py-2 font-mono text-[11.5px]">
                                    {lot.purchaseDate}{" "}
                                    <span className="font-sans text-[11px] text-muted-foreground">
                                      ({lot.disposition === "full" ? "completo" : "parcial"}
                                      {lot.syntheticLot ? " · coste medio" : ""})
                                    </span>
                                  </td>
                                  <td className="px-3 py-2 text-right text-muted-foreground">
                                    {lot.holdingYears.toFixed(1)} a ({lot.holdingDays} d)
                                  </td>
                                  <td className="px-3 py-2 text-right font-mono">
                                    {lot.quantitySold.toFixed(4)}
                                  </td>
                                  <td className="px-3 py-2 text-right text-muted-foreground">
                                    {money.format(lot.costBasisEur)} →{" "}
                                    {money.format(lot.proceedsEur)}
                                  </td>
                                  <td
                                    className={`px-3 py-2 text-right font-medium ${
                                      lot.gainLossEur >= 0 ? "text-positive" : "text-negative"
                                    }`}
                                  >
                                    {lot.gainLossEur >= 0 ? "+" : ""}
                                    {money.format(lot.gainLossEur)} ({lot.gainLossPct >= 0 ? "+" : ""}
                                    {lot.gainLossPct.toFixed(1)}%)
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      )}

                      {sell.irpfBracketsApplied.length > 0 && (
                        <div className="flex flex-wrap items-center gap-2 text-[11.5px] tabular-nums text-muted-foreground">
                          <span>Tramos IRPF aplicados:</span>
                          {sell.irpfBracketsApplied.map((b, i) => (
                            <span
                              key={i}
                              className="rounded border border-border bg-muted/30 px-2 py-0.5 text-foreground"
                            >
                              {b.ratePct}% sobre {money.format(b.taxableSliceEur)} ={" "}
                              {money.format(b.taxEur)}
                            </span>
                          ))}
                        </div>
                      )}

                      {sell.warnings.length > 0 && (
                        <div className="space-y-1 rounded-md border border-warning/30 bg-warning/5 p-2.5 text-[12px] text-muted-foreground">
                          {sell.warnings.map((w, i) => (
                            <div key={i} className="flex items-start gap-1.5">
                              <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" />
                              <span>{w}</span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* 3. Cosecha de pérdidas fiscales (Tax-Loss Harvesting) */}
            {tlhCandidates.length > 0 && (
              <div className="space-y-2.5">
                <h4 className="text-[13px] font-semibold text-foreground">
                  3. Candidatos de cosecha de pérdidas (compensación IRPF y regla de 2 meses)
                </h4>
                <div className="overflow-x-auto rounded-lg border border-border">
                  <table className="w-full min-w-[600px] text-[13px]">
                    <thead className="bg-muted/40">
                      <tr className="text-left text-[11px] uppercase tracking-[0.14em] text-muted-foreground">
                        <th className="px-3.5 py-2.5 font-medium">Posición</th>
                        <th className="px-3.5 py-2.5 text-right font-medium">Valor actual</th>
                        <th className="px-3.5 py-2.5 text-right font-medium">Minusvalía FIFO</th>
                        <th className="px-3.5 py-2.5 text-right font-medium">Escudo mín. (19%)</th>
                        <th className="px-3.5 py-2.5 font-medium">Regla anti-aplicación (2m)</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border tabular-nums">
                      {tlhCandidates.map((c) => (
                        <tr key={c.positionId}>
                          <td className="px-3.5 py-2.5">
                            <span className="font-medium text-foreground">{c.name}</span>
                            {c.ticker && (
                              <span className="ml-1.5 font-mono text-[11px] text-muted-foreground">
                                {c.ticker}
                              </span>
                            )}
                          </td>
                          <td className="px-3.5 py-2.5 text-right text-muted-foreground">
                            {money.format(c.marketValueEur)}
                          </td>
                          <td className="px-3.5 py-2.5 text-right font-medium text-negative">
                            {money.format(c.latentLossEur)}
                          </td>
                          <td className="px-3.5 py-2.5 text-right font-medium text-positive">
                            {money.format(c.potentialTaxShield19PctEur)}
                          </td>
                          <td className="px-3.5 py-2.5 text-[12px]">
                            {c.recentPurchaseWithin2Months ? (
                              <span className="text-warning">
                                Compra en últimos 2 meses (bloqueada hoy)
                              </span>
                            ) : c.activeDcaPlanConflict ? (
                              <span className="text-warning">
                                Pausar DCA 2 meses tras vender
                              </span>
                            ) : (
                              <span className="text-positive">Sin compras en últimos 2 meses</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            <p className="text-[11.5px] leading-relaxed text-muted-foreground">{data.auditNote}</p>
          </>
        ) : null}
      </div>
    </SectionCard>
  );
}
