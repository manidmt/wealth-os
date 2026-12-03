import { useMemo, useState } from "react";
import { AlertTriangle, Bitcoin, Lock, SlidersHorizontal } from "lucide-react";
import { useMoney } from "@/components/app/CurrencyProvider";
import { KpiCard } from "@/components/app/KpiCard";
import { PlatformBadge } from "@/components/app/PlatformBadge";
import { PositionSheet } from "@/components/app/PositionSheet";
import { SectionCard } from "@/components/app/SectionCard";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import {
  computeAllocation,
  DEFAULT_SETTINGS,
  SLEEVES,
  type Sleeve,
  type SleeveStatus,
} from "@/lib/allocation";
import { useAllocationSettings } from "@/lib/allocation-api";
import { useCashAccounts } from "@/lib/cash-api";
import { usePortfolioPositions, type PortfolioPosition } from "@/lib/portfolio-api";
import { AllocationSettingsDialog } from "./AllocationSettingsDialog";
import { ContributionSplitCard } from "./ContributionSplitCard";
import { FifoRebalanceCard } from "./FifoRebalanceCard";

const SLEEVE_LABELS: Record<Sleeve, string> = {
  rv: "Renta variable",
  rf: "Renta fija y liquidez",
  gold: "Oro",
  btc: "Bitcoin",
};

const SLEEVE_BAR_COLORS: Record<Sleeve, string> = {
  rv: "bg-[var(--chart-1)]",
  rf: "bg-[var(--chart-2)]",
  gold: "bg-[var(--chart-3)]",
  btc: "bg-[var(--chart-4)]",
};

const STATUS_META: Record<SleeveStatus, { label: string; textClass: string; badgeClass: string }> =
  {
    ok: {
      label: "En banda",
      textClass: "text-positive",
      badgeClass: "bg-positive/10 text-positive ring-1 ring-positive/25",
    },
    over: {
      label: "Por encima",
      textClass: "text-warning",
      badgeClass: "bg-warning/10 text-warning ring-1 ring-warning/25",
    },
    under: {
      label: "Por debajo",
      textClass: "text-negative",
      badgeClass: "bg-negative/10 text-negative ring-1 ring-negative/25",
    },
  };

const MONTH_NAMES = [
  "Enero",
  "Febrero",
  "Marzo",
  "Abril",
  "Mayo",
  "Junio",
  "Julio",
  "Agosto",
  "Septiembre",
  "Octubre",
  "Noviembre",
  "Diciembre",
];

type Props = {
  onSwitchToPositions?: () => void;
};

export function AllocationTab({ onSwitchToPositions }: Props) {
  const money = useMoney();
  const { data: positions = [], isLoading: positionsLoading } = usePortfolioPositions();
  const { data: cashAccounts = [], isLoading: cashLoading } = useCashAccounts();
  const { data: settings = DEFAULT_SETTINGS, isLoading: settingsLoading } = useAllocationSettings();

  const [settingsOpen, setSettingsOpen] = useState(false);
  const [editingPosition, setEditingPosition] = useState<PortfolioPosition | null>(null);
  const [showAllUnclassified, setShowAllUnclassified] = useState(false);

  const allocation = useMemo(
    () => computeAllocation({ positions, cashAccounts, settings }),
    [positions, cashAccounts, settings],
  );

  const editingLive = editingPosition
    ? (positions.find((p) => p.id === editingPosition.id) ?? editingPosition)
    : null;

  const isLoading = positionsLoading || cashLoading || settingsLoading;
  const hasClassifiedPositions = positions.some((p) => p.allocRole !== null);
  const isEmpty = allocation.coreTotalEur === 0 && !hasClassifiedPositions;

  const sortedSatellites = useMemo(
    () => [...allocation.satellites.positions].sort((a, b) => b.marketValueEur - a.marketValueEur),
    [allocation.satellites.positions],
  );

  const proxyPositions = useMemo(
    () =>
      positions.filter(
        (p) =>
          p.btcProxy &&
          (p.allocRole === "satellite" || (p.allocRole === "core" && p.allocSleeve !== "btc")),
      ),
    [positions],
  );

  const visibleUnclassified = showAllUnclassified
    ? allocation.unclassified
    : allocation.unclassified.slice(0, 8);

  const emergencyPct =
    allocation.emergency.targetEur > 0
      ? Math.min(100, (allocation.emergency.fundedEur / allocation.emergency.targetEur) * 100)
      : 100;

  const ritualLabel = MONTH_NAMES[(settings.ritualMonth - 1) % 12] ?? "Enero";

  if (isLoading) {
    return (
      <div className="space-y-6 px-4 py-8 md:px-8">
        <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="h-32 animate-pulse rounded-xl border border-border bg-card" />
          ))}
        </div>
        <div className="h-72 animate-pulse rounded-xl border border-border bg-card" />
      </div>
    );
  }

  return (
    <div className="space-y-8 px-4 py-8 md:px-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[12.5px] text-muted-foreground">
          Banda ±{settings.bandPts} pts · Tope satélites {settings.satelliteCapPct}% · Ritual anual:{" "}
          {ritualLabel}
        </p>
        <Button variant="outline" size="sm" onClick={() => setSettingsOpen(true)}>
          <SlidersHorizontal className="h-3.5 w-3.5" />
          Ajustes
        </Button>
      </div>

      {allocation.unclassified.length > 0 && (
        <div className="rounded-xl border border-warning/40 bg-warning/10 p-4 text-[13px]">
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
            <div className="min-w-0 flex-1 space-y-2">
              <div className="font-medium text-foreground">
                {allocation.unclassified.length}{" "}
                {allocation.unclassified.length === 1
                  ? "posición sin clasificar: se excluye de estos cálculos"
                  : "posiciones sin clasificar: se excluyen de estos cálculos"}
              </div>
              <p className="text-[12px] text-muted-foreground">
                Pulsa una posición para clasificarla como Core o Satélite desde la sección
                «Asignación».
              </p>
              <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                {visibleUnclassified.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => setEditingPosition(p)}
                    className="inline-flex items-center gap-1.5 rounded-md border border-border bg-background/80 px-2.5 py-1 text-[12px] font-medium text-foreground transition hover:border-border-strong hover:bg-background"
                  >
                    <span>{p.assetName}</span>
                    <span className="tabular-nums text-muted-foreground">
                      {money.format1(p.marketValueEur)}
                    </span>
                  </button>
                ))}
                {allocation.unclassified.length > 8 && (
                  <button
                    type="button"
                    onClick={() => setShowAllUnclassified((v) => !v)}
                    className="px-2 py-1 text-[12px] font-medium text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
                  >
                    {showAllUnclassified
                      ? "Ver menos"
                      : `Ver todas (${allocation.unclassified.length})`}
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {isEmpty ? (
        <SectionCard
          title="Todavía no hay activos clasificados"
          description="Clasifica tus posiciones y cuentas de efectivo para ver el desglose core-satélite y el reparto de aportaciones."
        >
          <div className="space-y-4 text-[13px] text-muted-foreground">
            <ul className="list-disc space-y-1.5 pl-5">
              <li>
                <span className="font-medium text-foreground">Posiciones:</span> abre cualquier
                posición en la pestaña «Posiciones» (o pulsa una de las de arriba) y asigna en la
                sección «Asignación» si pertenece al Core (y su tramo) o a Satélites.
              </li>
              <li>
                <span className="font-medium text-foreground">Cuentas de efectivo:</span> desde la
                tarjeta «Cuentas de efectivo» en Inicio, indica si cada cuenta es de Emergencia,
                Liquidez o Excluida.
              </li>
            </ul>
            <div className="flex flex-wrap gap-2 pt-1">
              {onSwitchToPositions && (
                <Button variant="outline" size="sm" onClick={onSwitchToPositions}>
                  Ir a Posiciones
                </Button>
              )}
              <Button variant="outline" size="sm" onClick={() => setSettingsOpen(true)}>
                Configurar pesos objetivo
              </Button>
            </div>
          </div>
        </SectionCard>
      ) : (
        <>
          <section className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
            <KpiCard
              accent="primary"
              label="Patrimonio invertible"
              value={money.format(allocation.investableEur)}
              hint={`Core ${money.format1(allocation.coreTotalEur)} · Satélites ${money.format1(allocation.satellites.valueEur)}`}
            />
            <KpiCard
              label="Colchón de emergencia"
              value={money.format(allocation.emergency.fundedEur)}
              hint={
                allocation.emergency.missingEur > 0
                  ? `Faltan ${money.format1(allocation.emergency.missingEur)} de ${money.format(allocation.emergency.targetEur)}`
                  : `Objetivo de ${money.format(allocation.emergency.targetEur)} cubierto`
              }
            />
            <KpiCard
              label="Satélites"
              value={`${allocation.satellites.weightPct.toFixed(2)}%`}
              badge={
                <span
                  className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                    allocation.satellites.overCap
                      ? "bg-negative/10 text-negative ring-1 ring-negative/25"
                      : "bg-positive/10 text-positive ring-1 ring-positive/25"
                  }`}
                >
                  {allocation.satellites.overCap ? "Supera tope" : "En tope"}
                </span>
              }
              hint={`Tope ${allocation.satellites.capPct}% · ${money.format1(allocation.satellites.valueEur)}`}
            />
            <KpiCard
              label="Exposición a bitcoin"
              value={money.format(allocation.btcExposure.totalEur)}
              hint={`${allocation.btcExposure.pctOfInvestable.toFixed(2)}% del invertible`}
            />
          </section>

          <section className="grid gap-5 lg:grid-cols-12">
            <div className="lg:col-span-7">
              <SectionCard
                title="Core frente a objetivo"
                description={
                  allocation.investableCashEur > 0
                    ? `Core total: ${money.format1(allocation.coreTotalEur)} (incluye ${money.format1(allocation.investableCashEur)} de liquidez invertible en Renta fija y liquidez)`
                    : `Core total: ${money.format1(allocation.coreTotalEur)}`
                }
              >
                <div className="space-y-5">
                  {SLEEVES.map((sleeve) => {
                    const info = allocation.sleeves[sleeve];
                    const meta = STATUS_META[info.status];
                    const barWidth = Math.min(100, Math.max(0, info.weightPct));
                    const targetLeft = Math.min(100, Math.max(0, info.targetPct));

                    return (
                      <div key={sleeve} className="space-y-2">
                        <div className="flex flex-wrap items-center justify-between gap-2 text-[13px]">
                          <div className="flex items-center gap-2 font-medium">
                            <span
                              className={`h-2.5 w-2.5 shrink-0 rounded-full ${SLEEVE_BAR_COLORS[sleeve]}`}
                            />
                            <span>{SLEEVE_LABELS[sleeve]}</span>
                          </div>
                          <div className="flex flex-wrap items-center gap-2.5 tabular-nums">
                            <span className="text-muted-foreground">
                              {money.format1(info.valueEur)}
                            </span>
                            <span className="font-semibold text-foreground">
                              {info.weightPct.toFixed(1)}%
                            </span>
                            <span className="text-[12px] text-muted-foreground">
                              / {info.targetPct.toFixed(0)}%
                            </span>
                            <span className={`text-[12px] font-medium ${meta.textClass}`}>
                              {info.devPts >= 0 ? "+" : ""}
                              {info.devPts.toFixed(1)} pts
                            </span>
                            <span
                              className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${meta.badgeClass}`}
                            >
                              {meta.label}
                            </span>
                          </div>
                        </div>

                        <div className="relative h-2.5 w-full rounded-full bg-muted">
                          <div
                            className={`h-full rounded-full transition-all ${SLEEVE_BAR_COLORS[sleeve]}`}
                            style={{ width: `${barWidth}%` }}
                          />
                          <div
                            aria-hidden
                            title={`Objetivo: ${info.targetPct}%`}
                            className="absolute -top-0.5 -bottom-0.5 w-0.5 rounded-full bg-foreground/75"
                            style={{ left: `${targetLeft}%` }}
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>
              </SectionCard>
            </div>

            <div className="lg:col-span-5">
              <ContributionSplitCard allocation={allocation} settings={settings} />
            </div>
          </section>

          <FifoRebalanceCard settings={settings} />

          <section className="grid gap-5 lg:grid-cols-12">
            <div className="lg:col-span-7">
              <SectionCard
                title="Satélites"
                description={`Peso sobre patrimonio invertible: ${allocation.satellites.weightPct.toFixed(2)}% frente a un tope del ${allocation.satellites.capPct}% · ${money.format1(allocation.satellites.valueEur)}`}
                actions={
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                      allocation.satellites.overCap
                        ? "bg-negative/10 text-negative ring-1 ring-negative/25"
                        : "bg-positive/10 text-positive ring-1 ring-positive/25"
                    }`}
                  >
                    {allocation.satellites.overCap ? "Excede el tope" : "Dentro del tope"}
                  </span>
                }
              >
                <div className="space-y-4">
                  <div className="space-y-1.5">
                    <div className="relative h-2.5 w-full rounded-full bg-muted">
                      <div
                        className={`h-full rounded-full transition-all ${
                          allocation.satellites.overCap ? "bg-negative" : "bg-primary"
                        }`}
                        style={{
                          width: `${Math.min(100, Math.max(0, allocation.satellites.weightPct))}%`,
                        }}
                      />
                      <div
                        aria-hidden
                        title={`Tope: ${allocation.satellites.capPct}%`}
                        className="absolute -top-0.5 -bottom-0.5 w-0.5 rounded-full bg-foreground/75"
                        style={{
                          left: `${Math.min(100, Math.max(0, allocation.satellites.capPct))}%`,
                        }}
                      />
                    </div>
                    <div className="flex justify-between text-[11.5px] tabular-nums text-muted-foreground">
                      <span>Actual: {allocation.satellites.weightPct.toFixed(2)}%</span>
                      <span>Tope: {allocation.satellites.capPct}%</span>
                    </div>
                  </div>

                  {sortedSatellites.length === 0 ? (
                    <p className="py-4 text-center text-[12.5px] text-muted-foreground">
                      Sin posiciones satélite clasificadas.
                    </p>
                  ) : (
                    <div className="divide-y divide-border rounded-lg border border-border">
                      {sortedSatellites.map((p) => {
                        const pctInv =
                          allocation.investableEur > 0
                            ? (p.marketValueEur / allocation.investableEur) * 100
                            : 0;
                        return (
                          <button
                            key={p.id}
                            type="button"
                            onClick={() => setEditingPosition(p)}
                            className="flex w-full items-center justify-between gap-3 px-3.5 py-2.5 text-left transition hover:bg-muted/40"
                          >
                            <div className="min-w-0 space-y-1">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="truncate text-[13px] font-medium text-foreground">
                                  {p.assetName}
                                </span>
                                {p.ticker && (
                                  <span className="font-mono text-[11px] text-muted-foreground">
                                    {p.ticker}
                                  </span>
                                )}
                                {p.frozen && (
                                  <span className="inline-flex items-center gap-1 rounded-full bg-muted px-2 py-0.5 text-[10.5px] font-medium text-muted-foreground">
                                    <Lock className="h-2.5 w-2.5" />
                                    congelada
                                  </span>
                                )}
                                {p.btcProxy && (
                                  <span className="inline-flex items-center gap-1 rounded-full bg-warning/10 px-2 py-0.5 text-[10.5px] font-medium text-warning ring-1 ring-warning/25">
                                    <Bitcoin className="h-2.5 w-2.5" />
                                    exposición BTC
                                  </span>
                                )}
                              </div>
                              <div>
                                <PlatformBadge name={p.platform} />
                              </div>
                            </div>
                            <div className="shrink-0 text-right tabular-nums">
                              <div className="text-[13px] font-medium text-foreground">
                                {money.format1(p.marketValueEur)}
                              </div>
                              <div className="text-[11.5px] text-muted-foreground">
                                {pctInv.toFixed(1)}%
                              </div>
                            </div>
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              </SectionCard>
            </div>

            <div className="space-y-5 lg:col-span-5">
              <SectionCard
                title="Colchón de emergencia"
                description="Cuentas de efectivo asignadas al rol Emergencia."
              >
                <div className="space-y-4">
                  <div className="space-y-2">
                    <div className="flex items-baseline justify-between text-[13px] tabular-nums">
                      <span className="font-semibold text-foreground">
                        {money.format1(allocation.emergency.fundedEur)}
                      </span>
                      <span className="text-muted-foreground">
                        Objetivo: {money.format1(allocation.emergency.targetEur)}
                      </span>
                    </div>
                    <Progress value={emergencyPct} />
                  </div>

                  <div className="space-y-1.5 border-t border-border pt-3 text-[12.5px]">
                    <div className="flex justify-between">
                      <span className="text-muted-foreground">Financiado</span>
                      <span className="font-medium tabular-nums">
                        {money.format1(allocation.emergency.fundedEur)}
                      </span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-muted-foreground">Objetivo</span>
                      <span className="tabular-nums">
                        {money.format1(allocation.emergency.targetEur)}
                      </span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-muted-foreground">Falta</span>
                      <span
                        className={`font-medium tabular-nums ${
                          allocation.emergency.missingEur > 0 ? "text-negative" : "text-positive"
                        }`}
                      >
                        {allocation.emergency.missingEur > 0
                          ? money.format1(allocation.emergency.missingEur)
                          : "Cubierto"}
                      </span>
                    </div>
                    {allocation.investableCashEur > 0 && (
                      <div className="flex justify-between pt-1 text-muted-foreground">
                        <span>Liquidez invertible (en Renta fija)</span>
                        <span className="tabular-nums text-foreground">
                          {money.format1(allocation.investableCashEur)}
                        </span>
                      </div>
                    )}
                  </div>
                </div>
              </SectionCard>

              <SectionCard
                title="Exposición a bitcoin"
                description="Suma de posiciones directas en bitcoin y posiciones marcadas como proxy."
              >
                <div className="space-y-2.5 text-[12.5px]">
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">Exposición directa</span>
                    <span className="tabular-nums">
                      {money.format1(allocation.btcExposure.directEur)}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">Exposición indirecta (proxy)</span>
                    <span className="tabular-nums">
                      {money.format1(allocation.btcExposure.proxyEur)}
                    </span>
                  </div>
                  <div className="flex justify-between border-t border-border pt-2.5 text-[13px] font-semibold">
                    <span>Total bitcoin</span>
                    <span className="tabular-nums">
                      {money.format1(allocation.btcExposure.totalEur)}
                    </span>
                  </div>
                  <div className="flex justify-between text-muted-foreground">
                    <span>Peso sobre patrimonio invertible</span>
                    <span className="font-medium tabular-nums text-foreground">
                      {allocation.btcExposure.pctOfInvestable.toFixed(2)}%
                    </span>
                  </div>
                  {proxyPositions.length > 0 && (
                    <div className="border-t border-border pt-2.5">
                      <div className="mb-1.5 text-[11px] uppercase tracking-[0.14em] text-muted-foreground">
                        Posiciones proxy
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {proxyPositions.map((p) => (
                          <span
                            key={p.id}
                            className="rounded-md border border-border bg-muted/30 px-2 py-0.5 text-[11.5px] text-foreground"
                          >
                            {p.assetName} · {money.format1(p.marketValueEur)}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              </SectionCard>
            </div>
          </section>
        </>
      )}

      <AllocationSettingsDialog
        open={settingsOpen}
        onOpenChange={setSettingsOpen}
        settings={settings}
      />

      {editingLive && (
        <PositionSheet
          mode="edit"
          position={editingLive}
          open={!!editingPosition}
          onOpenChange={(o) => {
            if (!o) setEditingPosition(null);
          }}
        />
      )}
    </div>
  );
}
