import { useEffect, useMemo, useState } from "react";
import { Link } from "@tanstack/react-router";
import { AlertTriangle, ArrowRight, CheckCircle2, ShieldAlert } from "lucide-react";
import {
  Area,
  ComposedChart,
  CartesianGrid,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useMoney } from "@/components/app/CurrencyProvider";
import { SectionCard } from "@/components/app/SectionCard";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useCashflowRunway, type CashflowRunwayEvent } from "@/lib/portfolio-intel-api";

const STATUS_BADGE = {
  healthy: {
    label: "Holgado",
    className: "bg-positive/10 text-positive ring-1 ring-positive/25",
  },
  tight: {
    label: "Bajo colchón operativo",
    className: "bg-warning/10 text-warning ring-1 ring-warning/25",
  },
  deficit: {
    label: "Riesgo de descubierto",
    className: "bg-negative/10 text-negative ring-1 ring-negative/25",
  },
} as const;

const EVENT_KIND_META: Record<
  CashflowRunwayEvent["kind"],
  { label: string; className: string }
> = {
  income: {
    label: "Ingreso",
    className: "bg-positive/10 text-positive ring-1 ring-positive/25",
  },
  recurring_expense: {
    label: "Gasto fijo",
    className: "bg-muted text-muted-foreground",
  },
  dca: {
    label: "Plan DCA",
    className: "bg-primary/10 text-foreground ring-1 ring-primary/25",
  },
  extra_outflow: {
    label: "Extra simulado",
    className: "bg-warning/10 text-warning ring-1 ring-warning/25",
  },
};

function shortDate(iso: string): string {
  const [, m, d] = iso.split("-");
  return `${d}/${m}`;
}

type Props = {
  compact?: boolean;
};

export function CashflowRunwayCard({ compact = false }: Props) {
  const money = useMoney();
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);

  const [horizonDays, setHorizonDays] = useState<number>(45);
  const [extraInput, setExtraInput] = useState<string>("0");
  const [bufferInput, setBufferInput] = useState<string>("");

  const parsedExtra = useMemo(() => {
    const n = Number(extraInput.trim().replace(",", "."));
    return Number.isFinite(n) && n > 0 ? n : 0;
  }, [extraInput]);

  const parsedBuffer = useMemo(() => {
    const clean = bufferInput.trim().replace(",", ".");
    if (!clean) return null;
    const n = Number(clean);
    return Number.isFinite(n) && n >= 0 ? n : null;
  }, [bufferInput]);

  const [debounced, setDebounced] = useState({
    extraPlannedOutflowEur: parsedExtra,
    safetyBufferEur: parsedBuffer,
  });

  useEffect(() => {
    const t = setTimeout(() => {
      setDebounced({
        extraPlannedOutflowEur: parsedExtra,
        safetyBufferEur: parsedBuffer,
      });
    }, 250);
    return () => clearTimeout(t);
  }, [parsedExtra, parsedBuffer]);

  const { data, isLoading, error } = useCashflowRunway({
    horizonDays,
    extraPlannedOutflowEur: compact ? 0 : debounced.extraPlannedOutflowEur,
    safetyBufferEur: compact ? null : debounced.safetyBufferEur,
  });

  const chartData = useMemo(
    () =>
      (data?.dailySeries ?? []).map((pt) => ({
        dateLabel: shortDate(pt.date),
        isoDate: pt.date,
        committed: Math.round(money.convert(pt.committedBalanceEur) * 100) / 100,
        projected: Math.round(money.convert(pt.projectedBalanceWithVariableEur) * 100) / 100,
      })),
    [data?.dailySeries, money],
  );

  const badge = data ? STATUS_BADGE[data.summary.status] : null;

  return (
    <SectionCard
      title={`Tesorería operativa · Runway a ${horizonDays} días`}
      description="Proyección determinista sobre cuentas con rol Liquidez (aislando Emergencia): cruza nómina, recibos recurrentes, planes DCA activos y ritmo mediano de gasto cotidiano."
      askPrompt="Ejecuta get_cashflow_runway a 45 días y dime cuál es mi saldo mínimo previsto, en qué fecha cae el valle antes de nómina y cuánto DCA extra puedo aportar hoy sin bajar del colchón de seguridad."
      actions={
        <div className="flex items-center gap-2">
          {badge && (
            <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${badge.className}`}>
              {badge.label}
            </span>
          )}
          {compact ? (
            <Link
              to="/planning"
              className="inline-flex items-center gap-1 rounded-md border border-border bg-card px-2.5 py-1 text-[12px] font-medium text-foreground/85 hover:border-border-strong hover:text-foreground"
            >
              Simular DCA <ArrowRight className="h-3 w-3" />
            </Link>
          ) : (
            <div className="flex items-center gap-1">
              {[30, 45, 60].map((d) => (
                <button
                  key={d}
                  type="button"
                  onClick={() => setHorizonDays(d)}
                  className={`rounded-md border px-2 py-0.5 text-[11.5px] font-medium tabular-nums transition ${
                    horizonDays === d
                      ? "border-primary bg-primary/10 text-foreground"
                      : "border-border text-muted-foreground hover:border-border-strong hover:text-foreground"
                  }`}
                >
                  {d}d
                </button>
              ))}
            </div>
          )}
        </div>
      }
    >
      {isLoading ? (
        <div className="space-y-3">
          <div className="grid gap-3 sm:grid-cols-4">
            {Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className="h-16 animate-pulse rounded-lg bg-muted/40" />
            ))}
          </div>
          <div className="h-52 animate-pulse rounded-lg bg-muted/40" />
        </div>
      ) : error ? (
        <div className="rounded-lg border border-border bg-muted/20 p-4 text-[13px] text-muted-foreground">
          No se pudo calcular el runway de tesorería:{" "}
          <span className="text-foreground">
            {error instanceof Error ? error.message : "servicio no disponible"}
          </span>
        </div>
      ) : data ? (
        <div className="space-y-5">
          {data.alerts.length > 0 ? (
            <div
              className={`rounded-lg border p-3.5 text-[12.5px] ${
                data.summary.status === "deficit"
                  ? "border-negative/35 bg-negative/10"
                  : "border-warning/35 bg-warning/10"
              }`}
            >
              <div className="space-y-1">
                {data.alerts.map((alert, idx) => (
                  <div key={idx} className="flex items-start gap-2">
                    {data.summary.status === "deficit" ? (
                      <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-negative" />
                    ) : (
                      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
                    )}
                    <span className="text-foreground">{alert}</span>
                  </div>
                ))}
              </div>
            </div>
          ) : (
            <div className="flex items-center gap-2 rounded-lg border border-positive/30 bg-positive/5 px-3.5 py-2.5 text-[12.5px]">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-positive" />
              <span className="text-foreground">
                Tesorería cubierta durante los próximos {data.horizonDays} días sin perforar el
                colchón operativo ({money.format(data.summary.safetyBufferEur)}).
              </span>
            </div>
          )}

          <div className="grid gap-3 rounded-lg border border-border bg-muted/20 p-3.5 text-[12.5px] sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <div className="text-muted-foreground">Liquidez operativa hoy</div>
              <div className="text-[15px] font-semibold tabular-nums text-foreground">
                {money.format(data.summary.startingLiquidityEur)}
              </div>
              <div className="text-[11px] text-muted-foreground">
                Emergencia aislada: {money.format1(data.cashBuckets.emergencyCushionEur)}
              </div>
            </div>

            <div>
              <div className="text-muted-foreground">Valle proyectado (con var.)</div>
              <div
                className={`text-[15px] font-semibold tabular-nums ${
                  data.summary.minProjectedBalanceEur < 0
                    ? "text-negative"
                    : data.summary.minProjectedBalanceEur < data.summary.safetyBufferEur
                      ? "text-warning"
                      : "text-foreground"
                }`}
              >
                {money.format(data.summary.minProjectedBalanceEur)}
              </div>
              <div className="text-[11px] tabular-nums text-muted-foreground">
                Fecha valle: {data.summary.minProjectedDate}
              </div>
            </div>

            <div>
              <div className="text-muted-foreground">Flujos en ventana ({data.horizonDays}d)</div>
              <div className="font-medium tabular-nums text-foreground">
                <span className="text-positive">
                  +{money.format1(data.summary.totalInflowsHorizonEur)}
                </span>{" "}
                ·{" "}
                <span className="text-muted-foreground">
                  −
                  {money.format1(
                    data.summary.totalFixedExpensesHorizonEur + data.summary.totalDcaHorizonEur,
                  )}
                </span>
              </div>
              <div className="text-[11px] tabular-nums text-muted-foreground">
                Fijos {money.format1(data.summary.totalFixedExpensesHorizonEur)} · DCA{" "}
                {money.format1(data.summary.totalDcaHorizonEur)}
              </div>
            </div>

            <div>
              <div className="text-muted-foreground">Margen DCA extra seguro hoy</div>
              <div className="text-[15px] font-semibold tabular-nums text-positive">
                {money.format(data.summary.maxSafeExtraDcaTodayEur)}
              </div>
              <div className="text-[11px] tabular-nums text-muted-foreground">
                Respetando buffer de {money.format1(data.summary.safetyBufferEur)}
              </div>
            </div>
          </div>

          {!compact && (
            <div className="grid gap-4 rounded-lg border border-border bg-card p-3.5 sm:grid-cols-3">
              <div className="space-y-1.5">
                <Label htmlFor="runway-extra-dca" className="text-[12px] text-muted-foreground">
                  Simular aportación / salida extra mañana (€)
                </Label>
                <Input
                  id="runway-extra-dca"
                  type="number"
                  min="0"
                  step="any"
                  value={extraInput}
                  onChange={(e) => setExtraInput(e.target.value)}
                  className="h-8 text-right text-[13px] tabular-nums"
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="runway-buffer" className="text-[12px] text-muted-foreground">
                  Colchón mínimo en cuenta operativa (€)
                </Label>
                <Input
                  id="runway-buffer"
                  type="number"
                  min="0"
                  step="any"
                  placeholder={`Auto (${data.summary.safetyBufferEur.toFixed(0)} €)`}
                  value={bufferInput}
                  onChange={(e) => setBufferInput(e.target.value)}
                  className="h-8 text-right text-[13px] tabular-nums"
                />
              </div>

              <div className="flex flex-col justify-end space-y-0.5 text-[11.5px] tabular-nums text-muted-foreground">
                <div>
                  Ritmo variable mediano:{" "}
                  <span className="font-medium text-foreground">
                    {money.format(data.recurringPatterns.variableDailyBurnEur)}/día
                  </span>
                </div>
                <div>
                  Valle pre-DCA:{" "}
                  <span className="font-medium text-foreground">
                    {money.format(data.summary.minPreDcaBalanceEur)}
                  </span>
                </div>
              </div>
            </div>
          )}

          {mounted ? (
            <div className="h-[220px] w-full">
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart
                  data={chartData}
                  margin={{ top: 8, right: 12, left: 0, bottom: 0 }}
                >
                  <defs>
                    <linearGradient id="runwayProjFill" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="var(--chart-1)" stopOpacity={0.25} />
                      <stop offset="100%" stopColor="var(--chart-1)" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
                  <XAxis
                    dataKey="dateLabel"
                    tickLine={false}
                    axisLine={false}
                    minTickGap={24}
                    stroke="var(--muted-foreground)"
                    fontSize={11}
                  />
                  <YAxis
                    tickLine={false}
                    axisLine={false}
                    width={54}
                    stroke="var(--muted-foreground)"
                    fontSize={11}
                    tickFormatter={(v: number) =>
                      Math.abs(v) >= 1000 ? `${(v / 1000).toFixed(1)}k` : String(Math.round(v))
                    }
                  />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "var(--card)",
                      border: "1px solid var(--border-strong)",
                      borderRadius: 10,
                      fontSize: 12,
                      color: "var(--foreground)",
                    }}
                    formatter={(val: unknown, name: unknown) => [
                      new Intl.NumberFormat("es-ES", {
                        style: "currency",
                        currency: money.code,
                      }).format(Number(val)),
                      name === "projected"
                        ? "Proyectado (con gasto var.)"
                        : "Solo fijos + DCA",
                    ]}
                  />
                  <ReferenceLine
                    y={money.convert(data.summary.safetyBufferEur)}
                    stroke="var(--warning)"
                    strokeDasharray="4 4"
                  />
                  <ReferenceLine y={0} stroke="var(--negative)" strokeOpacity={0.6} />
                  <Line
                    type="stepAfter"
                    dataKey="committed"
                    stroke="var(--chart-2)"
                    strokeWidth={1.75}
                    strokeDasharray="4 3"
                    dot={false}
                    isAnimationActive={false}
                  />
                  <Area
                    type="monotone"
                    dataKey="projected"
                    stroke="var(--chart-1)"
                    strokeWidth={2}
                    fill="url(#runwayProjFill)"
                    isAnimationActive={false}
                  />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="h-[220px] w-full animate-pulse rounded-lg bg-muted/40" />
          )}

          {!compact && data.events.length > 0 && (
            <div className="space-y-2">
              <div className="flex items-center justify-between text-[12px] text-muted-foreground">
                <span className="font-medium text-foreground">
                  Calendario de movimientos recurrentes y DCA previstos ({data.events.length})
                </span>
                <span>Línea ámbar discontinua = colchón operativo</span>
              </div>
              <div className="max-h-64 overflow-y-auto rounded-lg border border-border">
                <table className="w-full text-[12.5px]">
                  <thead className="sticky top-0 bg-muted/80 backdrop-blur">
                    <tr className="text-left text-[10.5px] uppercase tracking-[0.14em] text-muted-foreground">
                      <th className="px-3.5 py-2 font-medium">Fecha</th>
                      <th className="px-3.5 py-2 font-medium">Tipo</th>
                      <th className="px-3.5 py-2 font-medium">Concepto</th>
                      <th className="px-3.5 py-2 text-right font-medium">Importe</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border tabular-nums">
                    {data.events.map((ev, i) => {
                      const meta = EVENT_KIND_META[ev.kind];
                      return (
                        <tr key={`${ev.date}-${ev.label}-${i}`}>
                          <td className="px-3.5 py-2 font-mono text-[12px] text-muted-foreground">
                            {ev.date}
                            {ev.overduePending && (
                              <span className="ml-1.5 text-[10.5px] text-warning">(pend.)</span>
                            )}
                          </td>
                          <td className="px-3.5 py-2">
                            <span
                              className={`rounded-full px-2 py-0.5 text-[10.5px] font-medium ${meta.className}`}
                            >
                              {meta.label}
                            </span>
                          </td>
                          <td className="px-3.5 py-2 text-foreground">{ev.label}</td>
                          <td
                            className={`px-3.5 py-2 text-right font-medium ${
                              ev.signedAmountEur >= 0 ? "text-positive" : "text-foreground"
                            }`}
                          >
                            {ev.signedAmountEur >= 0 ? "+" : "−"}
                            {money.format(ev.amountEur)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      ) : null}
    </SectionCard>
  );
}
