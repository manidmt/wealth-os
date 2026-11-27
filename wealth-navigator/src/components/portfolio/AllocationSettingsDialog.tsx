import { useEffect, useMemo, useState, type FormEvent } from "react";
import { toast } from "sonner";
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
import type { AllocationSettings } from "@/lib/allocation";
import { useSaveAllocationSettings, validateSettings } from "@/lib/allocation-api";

const MONTHS = [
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

function parseInputNumber(value: string): number {
  const trimmed = value.trim();
  if (!trimmed) return Number.NaN;
  return Number(trimmed.replace(",", "."));
}

type Props = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  settings: AllocationSettings;
};

export function AllocationSettingsDialog({ open, onOpenChange, settings }: Props) {
  const saveSettings = useSaveAllocationSettings();

  const [targetRv, setTargetRv] = useState(String(settings.targetRv));
  const [targetRf, setTargetRf] = useState(String(settings.targetRf));
  const [targetGold, setTargetGold] = useState(String(settings.targetGold));
  const [targetBtc, setTargetBtc] = useState(String(settings.targetBtc));
  const [satelliteCapPct, setSatelliteCapPct] = useState(String(settings.satelliteCapPct));
  const [emergencyTargetEur, setEmergencyTargetEur] = useState(String(settings.emergencyTargetEur));
  const [bandPts, setBandPts] = useState(String(settings.bandPts));
  const [ritualMonth, setRitualMonth] = useState(String(settings.ritualMonth));

  useEffect(() => {
    if (!open) return;
    setTargetRv(String(settings.targetRv));
    setTargetRf(String(settings.targetRf));
    setTargetGold(String(settings.targetGold));
    setTargetBtc(String(settings.targetBtc));
    setSatelliteCapPct(String(settings.satelliteCapPct));
    setEmergencyTargetEur(String(settings.emergencyTargetEur));
    setBandPts(String(settings.bandPts));
    setRitualMonth(String(settings.ritualMonth));
    saveSettings.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, settings]);

  const draft = useMemo<AllocationSettings>(
    () => ({
      targetRv: parseInputNumber(targetRv),
      targetRf: parseInputNumber(targetRf),
      targetGold: parseInputNumber(targetGold),
      targetBtc: parseInputNumber(targetBtc),
      satelliteCapPct: parseInputNumber(satelliteCapPct),
      emergencyTargetEur: parseInputNumber(emergencyTargetEur),
      bandPts: parseInputNumber(bandPts),
      ritualMonth: Number(ritualMonth),
    }),
    [
      targetRv,
      targetRf,
      targetGold,
      targetBtc,
      satelliteCapPct,
      emergencyTargetEur,
      bandPts,
      ritualMonth,
    ],
  );

  const validationError = useMemo(() => validateSettings(draft), [draft]);
  const targetSum = draft.targetRv + draft.targetRf + draft.targetGold + draft.targetBtc;
  const sumValid = Number.isFinite(targetSum) && Math.abs(targetSum - 100) <= 0.01 + 1e-9;

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (validationError) return;
    saveSettings.mutate(draft, {
      onSuccess: () => {
        toast.success("Ajustes de asignación guardados");
        onOpenChange(false);
      },
    });
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Ajustes de asignación</DialogTitle>
          <DialogDescription>
            Pesos objetivo del core, tope de satélites, colchón de emergencia y banda de desviación.
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-2.5 rounded-lg border border-border bg-muted/20 p-3">
            <div className="flex items-center justify-between">
              <span className="text-[11px] uppercase tracking-[0.14em] text-muted-foreground">
                Pesos objetivo del core (%)
              </span>
              <span
                className={`text-[12px] font-medium tabular-nums ${
                  sumValid ? "text-positive" : "text-destructive"
                }`}
              >
                Suma: {Number.isFinite(targetSum) ? targetSum.toFixed(1) : "—"} %
              </span>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1">
                <Label htmlFor="alloc-rv" className="text-[12px]">
                  Renta variable
                </Label>
                <Input
                  id="alloc-rv"
                  type="number"
                  min="0"
                  max="100"
                  step="any"
                  value={targetRv}
                  onChange={(e) => setTargetRv(e.target.value)}
                  className="h-8 text-[13px] tabular-nums"
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="alloc-rf" className="text-[12px]">
                  Renta fija y liquidez
                </Label>
                <Input
                  id="alloc-rf"
                  type="number"
                  min="0"
                  max="100"
                  step="any"
                  value={targetRf}
                  onChange={(e) => setTargetRf(e.target.value)}
                  className="h-8 text-[13px] tabular-nums"
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="alloc-gold" className="text-[12px]">
                  Oro
                </Label>
                <Input
                  id="alloc-gold"
                  type="number"
                  min="0"
                  max="100"
                  step="any"
                  value={targetGold}
                  onChange={(e) => setTargetGold(e.target.value)}
                  className="h-8 text-[13px] tabular-nums"
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="alloc-btc" className="text-[12px]">
                  Bitcoin
                </Label>
                <Input
                  id="alloc-btc"
                  type="number"
                  min="0"
                  max="100"
                  step="any"
                  value={targetBtc}
                  onChange={(e) => setTargetBtc(e.target.value)}
                  className="h-8 text-[13px] tabular-nums"
                />
              </div>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <Label htmlFor="alloc-sat-cap" className="text-[12px]">
                Tope satélites (%)
              </Label>
              <Input
                id="alloc-sat-cap"
                type="number"
                min="0"
                max="100"
                step="any"
                value={satelliteCapPct}
                onChange={(e) => setSatelliteCapPct(e.target.value)}
                className="h-9 text-[13px] tabular-nums"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="alloc-band" className="text-[12px]">
                Banda (puntos)
              </Label>
              <Input
                id="alloc-band"
                type="number"
                min="0"
                step="any"
                value={bandPts}
                onChange={(e) => setBandPts(e.target.value)}
                className="h-9 text-[13px] tabular-nums"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <Label htmlFor="alloc-emergency" className="text-[12px]">
                Colchón objetivo (€)
              </Label>
              <Input
                id="alloc-emergency"
                type="number"
                min="0"
                step="any"
                value={emergencyTargetEur}
                onChange={(e) => setEmergencyTargetEur(e.target.value)}
                className="h-9 text-[13px] tabular-nums"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="alloc-ritual-month" className="text-[12px]">
                Mes del ritual
              </Label>
              <Select value={ritualMonth} onValueChange={setRitualMonth}>
                <SelectTrigger id="alloc-ritual-month" className="h-9 text-[13px]">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {MONTHS.map((label, idx) => (
                    <SelectItem key={idx + 1} value={String(idx + 1)} className="text-[13px]">
                      {label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>

          {validationError && <p className="text-[12px] text-destructive">{validationError}</p>}

          {saveSettings.isError && (
            <p className="text-[12px] text-destructive">
              {saveSettings.error instanceof Error
                ? saveSettings.error.message
                : "No se pudieron guardar los ajustes."}
            </p>
          )}

          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
              Cancelar
            </Button>
            <Button type="submit" disabled={validationError !== null || saveSettings.isPending}>
              {saveSettings.isPending ? "Guardando…" : "Guardar"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
