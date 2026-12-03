import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@/integrations/supabase/client", () => ({
  supabase: {
    auth: {
      getSession: vi.fn().mockResolvedValue({
        data: { session: { access_token: "test-jwt-token" } },
      }),
    },
  },
}));

import {
  fetchCashflowRunway,
  fetchPortfolioRadar,
  fetchRebalanceProposal,
} from "./portfolio-intel-api";

describe("portfolio-intel-api client", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("attaches Bearer JWT and refresh query params on fetchPortfolioRadar", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        asOf: "2026-12-03",
        includeWatchlist: true,
        daysFilings: 30,
        watchlistBackend: "supabase",
        tickers: [],
        anomalies: [],
        targetAlerts: [],
        recentFilings: [],
      }),
    });
    vi.stubGlobal("fetch", fetchMock);

    const res = await fetchPortfolioRadar({
      includeWatchlist: true,
      daysFilings: 30,
      refresh: true,
    });

    expect(res.daysFilings).toBe(30);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, opts] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/agent/portfolio/radar?include_watchlist=true&days_filings=30&refresh=true");
    expect(opts.headers.Authorization).toBe("Bearer test-jwt-token");
  });

  it("posts snake_case payload on fetchRebalanceProposal and surfaces backend detail on error", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({
          asOf: "2026-12-03",
          classificationMode: "explicit",
          settingsSource: "supabase",
          bandPct: 5,
          referencePortfolioEur: 10000,
          contributionMode: {
            newCashEur: 1500,
            newCashSource: "explicit",
            splitByBucketEur: { rv: 1500 },
            buyProposals: [],
            totalTaxImpactEur: 0,
            emergencyWarning: null,
          },
          rebalanceSellMode: {
            hasOverweightBeyondBand: false,
            overweightAlerts: [],
            sellProposals: [],
            summary: {
              totalGrossSellEur: 0,
              totalNetRealizedGainLossEur: 0,
              totalEstimatedIrpfTaxEur: 0,
              totalNetProceedsAfterTaxEur: 0,
              priorRealizedGainEur: 200,
            },
          },
          taxLossHarvestCandidates: [],
          executable: false,
          currency: "EUR",
          auditNote: "ok",
        }),
      })
      .mockResolvedValueOnce({
        ok: false,
        status: 401,
        json: async () => ({ detail: "No autorizado" }),
      });
    vi.stubGlobal("fetch", fetchMock);

    const ok = await fetchRebalanceProposal({
      newCashEur: 1500,
      bandPct: 5,
      priorRealizedGainEur: 200,
    });
    expect(ok.contributionMode.newCashEur).toBe(1500);
    const [, postOpts] = fetchMock.mock.calls[0];
    expect(postOpts.method).toBe("POST");
    expect(JSON.parse(postOpts.body)).toEqual({
      new_cash_eur: 1500,
      band_pct: 5,
      prior_realized_gain_eur: 200,
      custom_targets: null,
    });

    await expect(fetchRebalanceProposal({ newCashEur: 500 })).rejects.toThrow("No autorizado");
  });

  it("serializes horizon, safety buffer, and extra outflow on fetchCashflowRunway", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        asOf: "2026-12-03",
        endDate: "2027-01-17",
        horizonDays: 45,
        cashBuckets: {
          hasCashAccounts: true,
          operationalLiquidityEur: 1500,
          emergencyCushionEur: 9000,
          excludedCashEur: 0,
          totalCashEur: 10500,
          accounts: [],
        },
        recurringPatterns: {
          expenses: [],
          incomes: [],
          dcaPlans: [],
          monthlyRecurringExpensesEur: 0,
          monthlyRecurringIncomeEur: 0,
          monthlyDcaCommitmentsEur: 0,
          variableDailyBurnEur: 0,
        },
        summary: {
          status: "healthy",
          startingLiquidityEur: 1500,
          safetyBufferEur: 600,
          totalInflowsHorizonEur: 0,
          totalFixedExpensesHorizonEur: 0,
          totalDcaHorizonEur: 0,
          extraOutflowEur: 250,
          estimatedVariableSpendHorizonEur: 0,
          endingCommittedBalanceEur: 1250,
          endingProjectedBalanceEur: 1250,
          minCommittedBalanceEur: 1250,
          minCommittedDate: "2026-12-04",
          minProjectedBalanceEur: 1250,
          minProjectedDate: "2026-12-04",
          minPreDcaBalanceEur: 1500,
          maxSafeExtraDcaTodayEur: 900,
        },
        events: [],
        dailySeries: [],
        alerts: [],
        currency: "EUR",
      }),
    });
    vi.stubGlobal("fetch", fetchMock);

    const res = await fetchCashflowRunway({
      horizonDays: 45,
      safetyBufferEur: 600,
      extraPlannedOutflowEur: 250,
    });
    expect(res.summary.maxSafeExtraDcaTodayEur).toBe(900);
    const [url] = fetchMock.mock.calls[0];
    expect(url).toBe(
      "/api/agent/portfolio/cashflow-runway?horizon_days=45&safety_buffer_eur=600&extra_planned_outflow_eur=250",
    );
  });
});
