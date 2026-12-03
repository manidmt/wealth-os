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

import { fetchPortfolioRadar, fetchRebalanceProposal } from "./portfolio-intel-api";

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
});
