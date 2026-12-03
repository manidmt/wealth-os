import { useQuery, useQueryClient } from "@tanstack/react-query";
import { supabase } from "@/integrations/supabase/client";
import { useAuth } from "@/hooks/use-auth";

export type RadarFiling = {
  ticker?: string;
  name?: string;
  source?: "portfolio" | "watchlist" | "both";
  date: string;
  form: string;
  accessionNumber: string | null;
  items: string[];
  itemDescriptions: string[];
  description: string;
  url: string;
};

export type RadarTickerRow = {
  ticker: string;
  name: string;
  assetClass: string;
  source: "portfolio" | "watchlist" | "both";
  portfolioWeightPct: number;
  marketValueEur: number;
  watchlistNotes?: string;
  price?: number;
  currency?: string;
  yahooSymbol?: string;
  ret1dPct?: number | null;
  ret5dPct?: number | null;
  vol20dPct?: number | null;
  vol20dAnnualizedPct?: number | null;
  zScore1d?: number | null;
  anomaly2Sigma: boolean;
  anomalyDirection?: "up" | "down" | null;
  high52w?: number | null;
  dist52wHighPct?: number | null;
  targetBuyPrice?: number | null;
  distTargetBuyPct?: number | null;
  atOrBelowTarget?: boolean | null;
  quoteError?: string;
  secCik?: string | null;
  secError?: string;
  recentFilings: RadarFiling[];
};

export type RadarAnomaly = {
  ticker: string;
  name: string;
  source: "portfolio" | "watchlist" | "both";
  ret1dPct: number;
  vol20dPct: number;
  zScore1d: number;
  direction: "up" | "down" | null;
};

export type RadarTargetAlert = {
  ticker: string;
  name: string;
  price: number;
  currency: string;
  targetBuyPrice: number;
  distTargetBuyPct: number;
};

export type PortfolioRadarResponse = {
  asOf: string;
  includeWatchlist: boolean;
  daysFilings: number;
  watchlistBackend: string;
  tickers: RadarTickerRow[];
  anomalies: RadarAnomaly[];
  targetAlerts: RadarTargetAlert[];
  recentFilings: RadarFiling[];
  cached?: boolean;
  note?: string;
};

export type FifoConsumedLot = {
  lotId: string;
  purchaseDate: string;
  holdingDays: number;
  holdingYears: number;
  disposition: "full" | "partial";
  lotQuantityTotal: number;
  quantitySold: number;
  quantityRemaining: number;
  buyPriceEur: number;
  sellPriceEur: number;
  costBasisEur: number;
  proceedsEur: number;
  gainLossEur: number;
  gainLossPct: number;
  syntheticLot: boolean;
};

export type IrpfBracketApplied = {
  fromEur: number;
  toEur: number | null;
  ratePct: number;
  taxableSliceEur: number;
  taxEur: number;
};

export type FifoSellProposal = {
  bucket?: string;
  bucketLabel?: string;
  positionId: string;
  name: string;
  ticker: string | null;
  isin: string | null;
  assetType: string;
  requestedSellEur: number;
  sellAmountEur: number;
  totalUnitsSold: number;
  totalCostBasisEur: number;
  netGainLossEur: number;
  grossGainsEur: number;
  grossLossesEur: number;
  taxOutcome: "taxable_gain" | "tax_loss_harvest" | "neutral";
  estimatedIrpfTaxEur: number;
  effectiveTaxRatePct: number;
  irpfBracketsApplied: IrpfBracketApplied[];
  netProceedsAfterTaxEur: number;
  taxLossHarvestEur: number;
  antiApplicationRule: {
    applies: boolean;
    windowDays: number;
    recentPurchaseWithin2Months: boolean;
    recentPurchaseDates: string[];
    activeDcaPlanConflict: boolean;
    activeDcaPlans: string[];
  };
  traspasoEligible: boolean;
  traspasoNote: string | null;
  fifoLots: FifoConsumedLot[];
  warnings: string[];
};

export type OverweightAlert = {
  bucket: string;
  label: string;
  weightPct: number;
  targetPct: number;
  deviationPts: number;
  bandPct: number;
  trimToTargetEur: number;
  trimToBandEur: number;
};

export type ContributionBuyOrder = {
  bucket: string;
  bucketLabel: string;
  positionId: string | null;
  name: string;
  ticker: string | null;
  isin: string | null;
  amountEur: number;
  unitPriceEur: number | null;
  estimatedUnits: number | null;
  taxImpactEur: number;
  note?: string;
};

export type TaxLossHarvestCandidate = {
  positionId: string;
  name: string;
  ticker: string | null;
  marketValueEur: number;
  latentLossEur: number;
  potentialTaxShield19PctEur: number;
  recentPurchaseWithin2Months: boolean;
  activeDcaPlanConflict: boolean;
};

export type RebalanceProposalResponse = {
  asOf: string;
  classificationMode: "explicit" | "inferred";
  settingsSource: string;
  bandPct: number;
  referencePortfolioEur: number;
  contributionMode: {
    newCashEur: number;
    newCashSource: string;
    splitByBucketEur: Record<string, number>;
    buyProposals: ContributionBuyOrder[];
    totalTaxImpactEur: number;
    emergencyWarning: string | null;
  };
  rebalanceSellMode: {
    hasOverweightBeyondBand: boolean;
    overweightAlerts: OverweightAlert[];
    sellProposals: FifoSellProposal[];
    summary: {
      totalGrossSellEur: number;
      totalNetRealizedGainLossEur: number;
      totalEstimatedIrpfTaxEur: number;
      totalNetProceedsAfterTaxEur: number;
      priorRealizedGainEur: number;
    };
  };
  taxLossHarvestCandidates: TaxLossHarvestCandidate[];
  executable: boolean;
  currency: string;
  auditNote: string;
};

async function getAccessToken(): Promise<string> {
  const { data } = await supabase.auth.getSession();
  const token = data.session?.access_token;
  if (!token) {
    throw new Error("Sesión no autenticada");
  }
  return token;
}

export async function fetchAgentJson<T>(
  subpath: string,
  init: { method?: "GET" | "POST"; body?: unknown } = {},
): Promise<T> {
  const token = await getAccessToken();
  const headers: Record<string, string> = {
    Authorization: `Bearer ${token}`,
  };
  let serializedBody: string | undefined;
  if (init.body !== undefined) {
    headers["Content-Type"] = "application/json";
    serializedBody = JSON.stringify(init.body);
  }

  const method = init.method ?? "GET";
  let response = await fetch(`/api/agent${subpath}`, {
    method,
    headers,
    body: serializedBody,
  });

  if (
    response.status === 404 &&
    typeof window !== "undefined" &&
    (window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1")
  ) {
    response = await fetch(`http://127.0.0.1:8001/api${subpath}`, {
      method,
      headers,
      body: serializedBody,
    });
  }

  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const payload = (await response.json()) as { detail?: string; error?: string };
      detail = payload.detail ?? payload.error ?? detail;
    } catch {
      // ignore non-json body
    }
    throw new Error(detail);
  }

  return (await response.json()) as T;
}

export async function fetchPortfolioRadar(params: {
  includeWatchlist?: boolean;
  daysFilings?: number;
  refresh?: boolean;
}): Promise<PortfolioRadarResponse> {
  const qs = new URLSearchParams({
    include_watchlist: String(params.includeWatchlist ?? true),
    days_filings: String(params.daysFilings ?? 14),
  });
  if (params.refresh) qs.set("refresh", "true");
  return fetchAgentJson<PortfolioRadarResponse>(`/portfolio/radar?${qs.toString()}`);
}

export function usePortfolioRadar(params: {
  includeWatchlist?: boolean;
  daysFilings?: number;
} = {}) {
  const { user } = useAuth();
  const includeWatchlist = params.includeWatchlist ?? true;
  const daysFilings = params.daysFilings ?? 14;
  const queryClient = useQueryClient();
  const queryKey = ["portfolio-radar", user?.id, includeWatchlist, daysFilings] as const;

  const query = useQuery({
    queryKey,
    enabled: !!user,
    staleTime: 2 * 60_000,
    retry: 1,
    queryFn: () => fetchPortfolioRadar({ includeWatchlist, daysFilings }),
  });

  async function refresh() {
    const fresh = await fetchPortfolioRadar({ includeWatchlist, daysFilings, refresh: true });
    queryClient.setQueryData(queryKey, fresh);
    return fresh;
  }

  return { ...query, refresh };
}

export type RebalanceProposalParams = {
  newCashEur?: number | null;
  bandPct?: number;
  priorRealizedGainEur?: number;
  customTargets?: Record<string, number> | null;
};

export async function fetchRebalanceProposal(
  params: RebalanceProposalParams,
): Promise<RebalanceProposalResponse> {
  return fetchAgentJson<RebalanceProposalResponse>("/portfolio/rebalance-proposal", {
    method: "POST",
    body: {
      new_cash_eur: params.newCashEur ?? null,
      band_pct: params.bandPct ?? 5.0,
      prior_realized_gain_eur: params.priorRealizedGainEur ?? 0.0,
      custom_targets: params.customTargets ?? null,
    },
  });
}

export function useRebalanceProposal(params: RebalanceProposalParams, enabled = true) {
  const { user } = useAuth();
  return useQuery({
    queryKey: [
      "portfolio-rebalance-proposal",
      user?.id,
      params.newCashEur ?? null,
      params.bandPct ?? 5.0,
      params.priorRealizedGainEur ?? 0.0,
      params.customTargets ?? null,
    ],
    enabled: !!user && enabled,
    staleTime: 60_000,
    retry: 1,
    queryFn: () => fetchRebalanceProposal(params),
  });
}

export type CashflowRunwayEvent = {
  date: string;
  dayOffset: number;
  kind: "income" | "recurring_expense" | "dca" | "extra_outflow";
  label: string;
  category: string;
  amountEur: number;
  signedAmountEur: number;
  overduePending: boolean;
};

export type CashflowRunwayDailyPoint = {
  date: string;
  dayOffset: number;
  inflowsEur: number;
  fixedOutflowsEur: number;
  dcaOutflowsEur: number;
  netCommittedChangeEur: number;
  committedBalanceEur: number;
  projectedBalanceWithVariableEur: number;
  eventCount: number;
};

export type CashflowRunwayResponse = {
  asOf: string;
  endDate: string;
  horizonDays: number;
  cashBuckets: {
    hasCashAccounts: boolean;
    operationalLiquidityEur: number;
    emergencyCushionEur: number;
    excludedCashEur: number;
    totalCashEur: number;
    accounts: { name: string; balanceEur: number; role: "liquidity" | "emergency" | "excluded" }[];
  };
  recurringPatterns: {
    expenses: {
      concept: string;
      displayName: string;
      category: string;
      monthlyAmountEur: number;
      expectedDay: number;
      monthsSeen: number;
      settledThisMonth: boolean;
    }[];
    incomes: {
      concept: string;
      displayName: string;
      category: string;
      monthlyAmountEur: number;
      expectedDay: number;
      monthsSeen: number;
      settledThisMonth: boolean;
    }[];
    dcaPlans: {
      planId: string;
      name: string;
      assetName: string;
      frequency: "monthly" | "quarterly";
      plannedAmountEur: number;
      expectedDay: number;
      contributedThisMonth: boolean;
    }[];
    monthlyRecurringExpensesEur: number;
    monthlyRecurringIncomeEur: number;
    monthlyDcaCommitmentsEur: number;
    variableDailyBurnEur: number;
  };
  summary: {
    status: "healthy" | "tight" | "deficit";
    startingLiquidityEur: number;
    safetyBufferEur: number;
    totalInflowsHorizonEur: number;
    totalFixedExpensesHorizonEur: number;
    totalDcaHorizonEur: number;
    extraOutflowEur: number;
    estimatedVariableSpendHorizonEur: number;
    endingCommittedBalanceEur: number;
    endingProjectedBalanceEur: number;
    minCommittedBalanceEur: number;
    minCommittedDate: string;
    minProjectedBalanceEur: number;
    minProjectedDate: string;
    minPreDcaBalanceEur: number;
    maxSafeExtraDcaTodayEur: number;
  };
  events: CashflowRunwayEvent[];
  dailySeries: CashflowRunwayDailyPoint[];
  alerts: string[];
  currency: string;
};

export type CashflowRunwayParams = {
  horizonDays?: number;
  safetyBufferEur?: number | null;
  extraPlannedOutflowEur?: number;
};

export async function fetchCashflowRunway(
  params: CashflowRunwayParams = {},
): Promise<CashflowRunwayResponse> {
  const qs = new URLSearchParams({
    horizon_days: String(params.horizonDays ?? 45),
  });
  if (params.safetyBufferEur != null) {
    qs.set("safety_buffer_eur", String(params.safetyBufferEur));
  }
  if (params.extraPlannedOutflowEur && params.extraPlannedOutflowEur > 0) {
    qs.set("extra_planned_outflow_eur", String(params.extraPlannedOutflowEur));
  }
  return fetchAgentJson<CashflowRunwayResponse>(`/portfolio/cashflow-runway?${qs.toString()}`);
}

export function useCashflowRunway(params: CashflowRunwayParams = {}, enabled = true) {
  const { user } = useAuth();
  return useQuery({
    queryKey: [
      "cashflow-runway",
      user?.id,
      params.horizonDays ?? 45,
      params.safetyBufferEur ?? null,
      params.extraPlannedOutflowEur ?? 0,
    ],
    enabled: !!user && enabled,
    staleTime: 60_000,
    retry: 1,
    queryFn: () => fetchCashflowRunway(params),
  });
}
