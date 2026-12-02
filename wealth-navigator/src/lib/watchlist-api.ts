import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { supabase } from "@/integrations/supabase/client";
import { useAuth } from "@/hooks/use-auth";

export type WatchlistAssetClass = "stock" | "etf" | "crypto" | "fund" | "bond" | "gold" | "other";

export const WATCHLIST_ASSET_CLASS_LABELS: Record<WatchlistAssetClass, string> = {
  stock: "Acción",
  etf: "ETF",
  crypto: "Crypto",
  fund: "Fondo",
  bond: "Bono / RF",
  gold: "Oro / Metales",
  other: "Otro",
};

export type WatchlistItem = {
  id: string;
  ticker: string;
  name: string;
  assetClass: WatchlistAssetClass;
  targetBuyPrice: number | null;
  currency: string;
  notes: string;
  cik: string | null;
  updatedAt: string;
};

export type WatchlistQueryResult = {
  items: WatchlistItem[];
  backend: "supabase" | "local";
};

export type UpsertWatchlistInput = {
  ticker: string;
  name: string;
  assetClass: WatchlistAssetClass;
  targetBuyPrice: number | null;
  currency: string;
  notes?: string;
  cik?: string | null;
};

const VALID_CLASSES = new Set<WatchlistAssetClass>([
  "stock",
  "etf",
  "crypto",
  "fund",
  "bond",
  "gold",
  "other",
]);

export function normalizeWatchlistTicker(raw: string): string {
  return raw.trim().toUpperCase();
}

export function normalizeCik(raw?: string | null): string | null {
  const trimmed = (raw ?? "").trim();
  if (!trimmed) return null;
  if (!/^\d{1,10}$/.test(trimmed)) return null;
  return String(Number(trimmed)).padStart(10, "0");
}

export function validateWatchlistInput(input: UpsertWatchlistInput): string | null {
  const ticker = normalizeWatchlistTicker(input.ticker);
  if (!ticker) return "Indica un ticker válido.";
  if (ticker.length > 20 || !/^[A-Z0-9.\-^=]+$/.test(ticker)) {
    return "El ticker contiene caracteres no válidos.";
  }
  if (!input.name.trim()) {
    return "Indica un nombre descriptivo para el activo.";
  }
  if (!VALID_CLASSES.has(input.assetClass)) {
    return "Clase de activo no válida.";
  }
  if (input.targetBuyPrice !== null) {
    if (!Number.isFinite(input.targetBuyPrice) || input.targetBuyPrice <= 0) {
      return "El precio objetivo debe ser mayor que 0.";
    }
  }
  const currency = input.currency.trim().toUpperCase();
  if (!/^[A-Z]{3}$/.test(currency)) {
    return "La divisa debe ser un código ISO de 3 letras (ej. USD, EUR).";
  }
  if (input.cik && input.cik.trim() && !/^\d{1,10}$/.test(input.cik.trim())) {
    return "El CIK de la SEC debe tener entre 1 y 10 dígitos.";
  }
  return null;
}

export function isMissingWatchlistTableError(err: unknown): boolean {
  if (!err || typeof err !== "object") return false;
  const anyErr = err as { code?: string; message?: string; details?: string };
  const text = `${anyErr.code ?? ""} ${anyErr.message ?? ""} ${anyErr.details ?? ""}`.toLowerCase();
  return (
    text.includes("pgrst205") ||
    text.includes("42p01") ||
    text.includes("watchlist_items") ||
    text.includes("could not find the table") ||
    text.includes("does not exist")
  );
}

function storageKey(userId: string): string {
  return `wealth-os:watchlist:${userId}`;
}

function readLocalWatchlist(userId: string): WatchlistItem[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(storageKey(userId));
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((x) => x && typeof x.ticker === "string")
      .sort((a: WatchlistItem, b: WatchlistItem) => a.ticker.localeCompare(b.ticker));
  } catch {
    return [];
  }
}

function writeLocalWatchlist(userId: string, items: WatchlistItem[]): void {
  if (typeof window === "undefined") return;
  const sorted = [...items].sort((a, b) => a.ticker.localeCompare(b.ticker));
  window.localStorage.setItem(storageKey(userId), JSON.stringify(sorted));
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
function rowToWatchlistItem(row: any): WatchlistItem {
  const rawClass = String(row.asset_class ?? "stock").toLowerCase() as WatchlistAssetClass;
  return {
    id: String(row.id ?? row.ticker),
    ticker: normalizeWatchlistTicker(String(row.ticker ?? "")),
    name: String(row.name ?? row.ticker ?? ""),
    assetClass: VALID_CLASSES.has(rawClass) ? rawClass : "other",
    targetBuyPrice: row.target_buy_price != null ? Number(row.target_buy_price) : null,
    currency: String(row.currency ?? "USD").toUpperCase(),
    notes: String(row.notes ?? ""),
    cik: row.cik ? String(row.cik) : null,
    updatedAt: String(row.updated_at ?? new Date().toISOString()),
  };
}

export function useWatchlist() {
  const { user } = useAuth();
  return useQuery<WatchlistQueryResult>({
    queryKey: ["watchlist-items", user?.id],
    queryFn: async () => {
      const userId = user!.id;
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const { data, error } = await (supabase as any)
        .from("watchlist_items")
        .select("id, ticker, name, asset_class, target_buy_price, currency, notes, cik, updated_at")
        .eq("user_id", userId)
        .order("ticker", { ascending: true });

      if (error) {
        if (isMissingWatchlistTableError(error)) {
          return { items: readLocalWatchlist(userId), backend: "local" };
        }
        throw error;
      }

      const supaItems: WatchlistItem[] = (data ?? []).map(rowToWatchlistItem);
      const byTicker = new Map(supaItems.map((it) => [it.ticker, it]));
      for (const localIt of readLocalWatchlist(userId)) {
        if (!byTicker.has(localIt.ticker)) {
          byTicker.set(localIt.ticker, localIt);
        }
      }
      return {
        items: [...byTicker.values()].sort((a, b) => a.ticker.localeCompare(b.ticker)),
        backend: "supabase",
      };
    },
    enabled: !!user,
    staleTime: 30_000,
  });
}

export function useUpsertWatchlistItem() {
  const { user } = useAuth();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (input: UpsertWatchlistInput) => {
      if (!user) throw new Error("No autenticado");
      const errMsg = validateWatchlistInput(input);
      if (errMsg) throw new Error(errMsg);

      const ticker = normalizeWatchlistTicker(input.ticker);
      const currency = input.currency.trim().toUpperCase();
      const cik = normalizeCik(input.cik);
      const notes = (input.notes ?? "").trim();

      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const { error } = await (supabase as any).from("watchlist_items").upsert(
        {
          user_id: user.id,
          ticker,
          name: input.name.trim(),
          asset_class: input.assetClass,
          target_buy_price: input.targetBuyPrice,
          currency,
          notes: notes || null,
          cik,
          updated_at: new Date().toISOString(),
        },
        { onConflict: "user_id,ticker" },
      );

      if (error) {
        if (isMissingWatchlistTableError(error)) {
          const current = readLocalWatchlist(user.id).filter((x) => x.ticker !== ticker);
          current.push({
            id: `local-${ticker}`,
            ticker,
            name: input.name.trim(),
            assetClass: input.assetClass,
            targetBuyPrice: input.targetBuyPrice,
            currency,
            notes,
            cik,
            updatedAt: new Date().toISOString(),
          });
          writeLocalWatchlist(user.id, current);
          return { backend: "local" as const };
        }
        throw error;
      }

      const remainingLocal = readLocalWatchlist(user.id).filter((x) => x.ticker !== ticker);
      writeLocalWatchlist(user.id, remainingLocal);
      return { backend: "supabase" as const };
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["watchlist-items"] });
    },
  });
}

export function useDeleteWatchlistItem() {
  const { user } = useAuth();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (tickerRaw: string) => {
      if (!user) throw new Error("No autenticado");
      const ticker = normalizeWatchlistTicker(tickerRaw);

      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const { error } = await (supabase as any)
        .from("watchlist_items")
        .delete()
        .eq("user_id", user.id)
        .eq("ticker", ticker);

      if (error && !isMissingWatchlistTableError(error)) {
        throw error;
      }

      const remaining = readLocalWatchlist(user.id).filter((x) => x.ticker !== ticker);
      writeLocalWatchlist(user.id, remaining);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["watchlist-items"] });
    },
  });
}
