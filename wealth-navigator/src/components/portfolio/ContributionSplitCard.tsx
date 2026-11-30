import { useMemo, useState } from "react";
import { useMoney } from "@/components/app/CurrencyProvider";
import { SectionCard } from "@/components/app/SectionCard";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  SLEEVES,
  suggestContribution,
  type AllocationResult,
  type AllocationSettings,
  type Sleeve,
} from "@/lib/allocation";

const SLEEVE_LABELS: Record<Sleeve, string> = {
  rv: "Renta variable",
  rf: "Renta fija y liquidez",
  gold: "Oro",
  btc: "Bitcoin",
};

const CURRENCY_LOCALES: Record<string, string> = {
  EUR: "es-ES",
  USD: "en-US",
  GBP: "en-GB",
  CAD: "en-CA",
};

const PRESET_AMOUNTS = [500, 1000, 2000];

type Props = {
  allocation: AllocationResult;
  settings: AllocationSettings;
};

export function ContributionSplitCard({ allocation, settings }: Props) {
  const money = useMoney();
  const [amountInput, setAmountInput] = useState("1000");

  const amountEur = useMemo(() => {
    const parsed = Number(amountInput.replace(",", "."));
    return Number.isFinite(parsed) && parsed > 0 ? parsed : 0;
  }, [amountInput]);

  const split = useMemo(
    () => suggestContribution(amountEur, allocation, settings),
    [amountEur, allocation, settings],
  );

  const splitTotal = SLEEVES.reduce((sum, s) => sum + split[s], 0);
  const postCoreTotal = allocation.coreTotalEur + splitTotal;

  const formatCents = (eur: number) =>
    new Intl.NumberFormat(CURRENCY_LOCALES[money.code] ?? "es-ES", {
      style: "currency",
      currency: money.code,
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(money.convert(eur));

  return (
    <SectionCard
      title="Reparto de aportación"
      description="Reparto que acerca la cartera a tus pesos objetivo"
    >
      <div className="space-y-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="space-y-1.5">
            <Label htmlFor="contribution-amount" className="text-[12px] text-muted-foreground">
              Importe a aportar (€)
            </Label>
            <Input
              id="contribution-amount"
              type="number"
              min="0"
              step="any"
              placeholder="1000"
              value={amountInput}
              onChange={(e) => setAmountInput(e.target.value)}
              className="h-9 w-40 text-right text-[13px] tabular-nums"
            />
          </div>

          <div className="flex items-center gap-1.5">
            {PRESET_AMOUNTS.map((preset) => (
              <button
                key={preset}
                type="button"
                onClick={() => setAmountInput(String(preset))}
                className={`rounded-md border px-2.5 py-1 text-[12px] tabular-nums transition ${
                  amountEur === preset
                    ? "border-primary bg-primary/10 text-foreground"
                    : "border-border text-muted-foreground hover:border-border-strong hover:text-foreground"
                }`}
              >
                {preset.toLocaleString("es-ES")} €
              </button>
            ))}
          </div>
        </div>

        <div className="overflow-x-auto rounded-lg border border-border">
          <table className="w-full text-[13px]">
            <thead className="bg-muted/40">
              <tr className="text-left text-[11px] uppercase tracking-[0.14em] text-muted-foreground">
                <th className="px-3.5 py-2.5 font-medium">Tramo</th>
                <th className="px-3.5 py-2.5 text-right font-medium">Actual</th>
                <th className="px-3.5 py-2.5 text-right font-medium">Objetivo</th>
                <th className="px-3.5 py-2.5 text-right font-medium">Aportación</th>
                <th className="hidden px-3.5 py-2.5 text-right font-medium sm:table-cell">
                  Tras aportar
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {SLEEVES.map((sleeve) => {
                const info = allocation.sleeves[sleeve];
                const amount = split[sleeve];
                const postWeight =
                  postCoreTotal > 0 ? ((info.valueEur + amount) / postCoreTotal) * 100 : 0;

                return (
                  <tr key={sleeve}>
                    <td className="px-3.5 py-2.5 font-medium">{SLEEVE_LABELS[sleeve]}</td>
                    <td className="px-3.5 py-2.5 text-right tabular-nums text-muted-foreground">
                      {info.weightPct.toFixed(1)}%
                    </td>
                    <td className="px-3.5 py-2.5 text-right tabular-nums text-muted-foreground">
                      {info.targetPct.toFixed(0)}%
                    </td>
                    <td
                      className={`px-3.5 py-2.5 text-right tabular-nums font-medium ${
                        amount > 0 ? "text-foreground" : "text-muted-foreground"
                      }`}
                    >
                      {formatCents(amount)}
                    </td>
                    <td className="hidden px-3.5 py-2.5 text-right tabular-nums text-muted-foreground sm:table-cell">
                      {postCoreTotal > 0 ? `${postWeight.toFixed(1)}%` : "—"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
            <tfoot className="border-t border-border bg-muted/20">
              <tr className="text-[12.5px] font-medium">
                <td className="px-3.5 py-2.5">Total</td>
                <td className="px-3.5 py-2.5" />
                <td className="px-3.5 py-2.5" />
                <td className="px-3.5 py-2.5 text-right tabular-nums">{formatCents(splitTotal)}</td>
                <td className="hidden px-3.5 py-2.5 text-right tabular-nums text-muted-foreground sm:table-cell">
                  {postCoreTotal > 0 ? "100.0%" : "—"}
                </td>
              </tr>
            </tfoot>
          </table>
        </div>

        <p className="text-[11.5px] leading-relaxed text-muted-foreground">
          Cálculo solo con aportaciones positivas; los tramos por encima de su banda no reciben
          importe salvo que la aportación cubra antes el resto de desfases.
        </p>
      </div>
    </SectionCard>
  );
}
