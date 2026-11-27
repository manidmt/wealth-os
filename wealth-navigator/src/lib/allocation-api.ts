import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { supabase } from "@/integrations/supabase/client";
import { useAuth } from "@/hooks/use-auth";
import { DEFAULT_SETTINGS, type AllocationSettings, type Sleeve } from "./allocation";
import type { CashRole } from "./cash";

const SUM_TOLERANCE = 0.01 + 1e-9;

/** Validate allocation settings; returns a Spanish error message or null when valid. */
export function validateSettings(s: AllocationSettings): string | null {
  const targets = [s.targetRv, s.targetRf, s.targetGold, s.targetBtc];
  if (targets.some((v) => !Number.isFinite(v) || v < 0)) {
    return "Los pesos objetivo no pueden ser negativos.";
  }

  const sum = s.targetRv + s.targetRf + s.targetGold + s.targetBtc;
  if (Math.abs(sum - 100) > SUM_TOLERANCE) {
    return "Los pesos objetivo del core deben sumar 100 %.";
  }

  if (!Number.isFinite(s.satelliteCapPct) || s.satelliteCapPct < 0 || s.satelliteCapPct > 100) {
    return "El tope de satélites debe estar entre 0 y 100 %.";
  }

  if (!Number.isFinite(s.emergencyTargetEur) || s.emergencyTargetEur < 0) {
    return "El colchón de emergencia no puede ser negativo.";
  }

  if (!Number.isFinite(s.bandPts) || s.bandPts < 0) {
    return "La banda de desviación no puede ser negativa.";
  }

  if (!Number.isInteger(s.ritualMonth) || s.ritualMonth < 1 || s.ritualMonth > 12) {
    return "El mes del ritual debe estar entre 1 y 12.";
  }

  return null;
}

export function useAllocationSettings() {
  const { user } = useAuth();
  return useQuery<AllocationSettings>({
    queryKey: ["allocation-settings"],
    queryFn: async () => {
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const { data, error } = await (supabase as any)
        .from("allocation_settings")
        .select(
          "target_rv, target_rf, target_gold, target_btc, satellite_cap_pct, emergency_target_eur, band_pts, ritual_month",
        )
        .eq("user_id", user!.id)
        .maybeSingle();
      if (error) throw error;
      if (!data) return DEFAULT_SETTINGS;
      // PostgREST devuelve numeric como string → number
      return {
        targetRv: Number(data.target_rv),
        targetRf: Number(data.target_rf),
        targetGold: Number(data.target_gold),
        targetBtc: Number(data.target_btc),
        satelliteCapPct: Number(data.satellite_cap_pct),
        emergencyTargetEur: Number(data.emergency_target_eur),
        bandPts: Number(data.band_pts),
        ritualMonth: Number(data.ritual_month),
      };
    },
    enabled: !!user,
  });
}

export function useSaveAllocationSettings() {
  const { user } = useAuth();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (settings: AllocationSettings) => {
      const validationError = validateSettings(settings);
      if (validationError) throw new Error(validationError);
      if (!user) throw new Error("No autenticado");

      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const { error } = await (supabase as any).from("allocation_settings").upsert(
        {
          user_id: user.id,
          target_rv: settings.targetRv,
          target_rf: settings.targetRf,
          target_gold: settings.targetGold,
          target_btc: settings.targetBtc,
          satellite_cap_pct: settings.satelliteCapPct,
          emergency_target_eur: settings.emergencyTargetEur,
          band_pts: settings.bandPts,
          ritual_month: settings.ritualMonth,
          updated_at: new Date().toISOString(),
        },
        { onConflict: "user_id" },
      );
      if (error) throw error;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["allocation-settings"] });
    },
  });
}

export type SetPositionAllocationInput = {
  id: string;
  allocRole: "core" | "satellite" | null;
  allocSleeve: Sleeve | null;
  frozen: boolean;
  btcProxy: boolean;
};

export function useSetPositionAllocation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (input: SetPositionAllocationInput) => {
      if (input.allocRole === "core" && !input.allocSleeve) {
        throw new Error("Las posiciones core requieren un tramo asignado.");
      }
      const allocSleeve = input.allocRole === "core" ? input.allocSleeve : null;

      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const { error } = await (supabase as any)
        .from("portfolio_positions")
        .update({
          alloc_role: input.allocRole,
          alloc_sleeve: allocSleeve,
          frozen: input.frozen,
          btc_proxy: input.btcProxy,
        })
        .eq("id", input.id);
      if (error) throw error;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["portfolio-positions"] });
    },
  });
}

export type SetCashRoleInput = {
  id: string;
  cashRole: CashRole;
};

export function useSetCashRole() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (input: SetCashRoleInput) => {
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const { error } = await (supabase as any)
        .from("cash_accounts")
        // No tocar updated_at: marca la frescura del saldo, no la del rol.
        .update({ cash_role: input.cashRole })
        .eq("id", input.id);
      if (error) throw error;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["cash_accounts"] });
    },
  });
}
