import { describe, it, expect } from "vitest";
import { computeAllocation, suggestContribution, DEFAULT_SETTINGS } from "./allocation";
import type { PortfolioPosition } from "./portfolio-api";
import type { CashAccount } from "./cash";

function makePosition(overrides: Partial<PortfolioPosition>): PortfolioPosition {
  return {
    id: "pos-1",
    assetId: "pos-1",
    assetName: "Asset",
    ticker: "",
    isin: "",
    assetType: "stock",
    platform: "Broker",
    quantity: 1,
    avgCost: 1,
    currentPrice: 1,
    currency: "EUR",
    notes: "",
    openedAt: "2026-01-01",
    updatedAt: "2026-11-27",
    priceUpdatedAt: "2026-11-27",
    priceSource: "manual",
    rateToEur: 1,
    costBasis: 1,
    marketValue: 1,
    pnlValue: 0,
    pnlPct: 0,
    costBasisEur: 1,
    marketValueEur: 1,
    pnlValueEur: 0,
    portfolioWeight: 0,
    allocRole: null,
    allocSleeve: null,
    frozen: false,
    btcProxy: false,
    ...overrides,
  };
}

function makeCash(overrides: Partial<CashAccount>): CashAccount {
  return {
    id: "cash-1",
    name: "Account",
    balance: 0,
    updated_at: "2026-11-27",
    cash_role: "liquidity",
    ...overrides,
  };
}

function referencePositions(): PortfolioPosition[] {
  return [
    makePosition({
      id: "rv-1",
      assetName: "MSCI World",
      marketValueEur: 13909.61,
      allocRole: "core",
      allocSleeve: "rv",
    }),
    makePosition({
      id: "rv-2",
      assetName: "Fondo de Pensiones",
      marketValueEur: 1007.74,
      allocRole: "core",
      allocSleeve: "rv",
    }),
    makePosition({
      id: "gold-1",
      assetName: "Oro",
      marketValueEur: 1073.97,
      allocRole: "core",
      allocSleeve: "gold",
    }),
    makePosition({
      id: "btc-1",
      assetName: "Bitcoin",
      marketValueEur: 1447.95,
      allocRole: "core",
      allocSleeve: "btc",
    }),
    makePosition({
      id: "rf-1",
      assetName: "USDC",
      marketValueEur: 519.81,
      allocRole: "core",
      allocSleeve: "rf",
    }),
    makePosition({
      id: "sat-1",
      assetName: "MSCI Emerging",
      marketValueEur: 1160.17,
      allocRole: "satellite",
    }),
    makePosition({
      id: "sat-2",
      assetName: "Brookfield",
      marketValueEur: 752.96,
      allocRole: "satellite",
    }),
    makePosition({
      id: "sat-3",
      assetName: "Brookfield",
      marketValueEur: 692.13,
      allocRole: "satellite",
    }),
    makePosition({
      id: "sat-4",
      assetName: "CSU",
      marketValueEur: 417.56,
      allocRole: "satellite",
    }),
    makePosition({
      id: "sat-5",
      assetName: "Bayer",
      marketValueEur: 274.05,
      allocRole: "satellite",
    }),
    makePosition({
      id: "sat-6",
      assetName: "MSTR",
      marketValueEur: 210.89,
      allocRole: "satellite",
      frozen: true,
      btcProxy: true,
    }),
    makePosition({
      id: "sat-7",
      assetName: "SILV",
      marketValueEur: 44.04,
      allocRole: "satellite",
    }),
    makePosition({
      id: "sat-8",
      assetName: "Metaplanet",
      marketValueEur: 24.91,
      allocRole: "satellite",
      frozen: true,
      btcProxy: true,
    }),
    makePosition({
      id: "sat-9",
      assetName: "Quanterix",
      marketValueEur: 18.01,
      allocRole: "satellite",
    }),
    makePosition({
      id: "sat-10",
      assetName: "MSFT",
      marketValueEur: 13.36,
      allocRole: "satellite",
    }),
    makePosition({
      id: "sat-11",
      assetName: "GOOGL",
      marketValueEur: 9.29,
      allocRole: "satellite",
    }),
  ];
}

function referenceCash(): CashAccount[] {
  return [
    makeCash({
      id: "tr",
      name: "Trade Republic",
      balance: 10264.3,
      cash_role: "emergency",
    }),
    makeCash({
      id: "bbva",
      name: "BBVA",
      balance: 566.21,
      cash_role: "liquidity",
    }),
    makeCash({
      id: "pluxee",
      name: "Pluxee",
      balance: 153.0,
      cash_role: "excluded",
    }),
  ];
}

describe("computeAllocation", () => {
  it("computes the spec reference dataset accurately", () => {
    const result = computeAllocation({
      positions: referencePositions(),
      cashAccounts: referenceCash(),
      settings: DEFAULT_SETTINGS,
    });

    expect(result.emergency.targetEur).toBeCloseTo(9000, 2);
    expect(result.emergency.fundedEur).toBeCloseTo(9000, 2);
    expect(result.emergency.missingEur).toBeCloseTo(0, 2);

    expect(result.investableCashEur).toBeCloseTo(1830.51, 2);

    expect(result.sleeves.rf.valueEur).toBeCloseTo(2350.32, 2);
    expect(result.sleeves.rv.valueEur).toBeCloseTo(14917.35, 2);
    expect(result.sleeves.gold.valueEur).toBeCloseTo(1073.97, 2);
    expect(result.sleeves.btc.valueEur).toBeCloseTo(1447.95, 2);

    expect(result.coreTotalEur).toBeCloseTo(19789.59, 2);

    expect(result.sleeves.rv.status).toBe("over");
    expect(result.sleeves.rv.weightPct).toBeCloseTo(75.38, 2);
    expect(result.sleeves.rv.devPts).toBeCloseTo(10.38, 2);
    expect(result.sleeves.rf.status).toBe("ok");
    expect(result.sleeves.gold.status).toBe("under");
    expect(result.sleeves.btc.status).toBe("under");

    expect(result.satellites.valueEur).toBeCloseTo(3617.37, 2);
    expect(result.satellites.weightPct).toBeCloseTo(15.45, 2);
    expect(result.satellites.capPct).toBe(15);
    expect(result.satellites.overCap).toBe(true);
    expect(result.satellites.positions).toHaveLength(11);

    expect(result.investableEur).toBeCloseTo(23406.96, 2);

    expect(result.btcExposure.directEur).toBeCloseTo(1447.95, 2);
    expect(result.btcExposure.proxyEur).toBeCloseTo(235.8, 2);
    expect(result.btcExposure.totalEur).toBeCloseTo(1683.75, 2);
    expect(result.btcExposure.pctOfInvestable).toBeCloseTo((1683.75 / 23406.96) * 100, 2);

    expect(result.unclassified).toEqual([]);
  });

  it("handles unclassified positions without NaN and excludes them from all calculations", () => {
    const unclassifiedPositions = referencePositions().map((p) => ({
      ...p,
      allocRole: null,
      allocSleeve: null,
    }));

    const result = computeAllocation({
      positions: unclassifiedPositions,
      cashAccounts: [],
      settings: DEFAULT_SETTINGS,
    });

    expect(result.unclassified).toHaveLength(16);
    expect(result.coreTotalEur).toBe(0);
    expect(result.investableEur).toBe(0);
    expect(result.sleeves.rv.weightPct).toBe(0);
    expect(result.sleeves.rf.weightPct).toBe(0);
    expect(result.sleeves.gold.weightPct).toBe(0);
    expect(result.sleeves.btc.weightPct).toBe(0);
    expect(result.satellites.weightPct).toBe(0);
    expect(result.btcExposure.totalEur).toBe(0);
    expect(result.btcExposure.pctOfInvestable).toBe(0);
    expect(Number.isNaN(result.sleeves.rv.weightPct)).toBe(false);
    expect(Number.isNaN(result.satellites.weightPct)).toBe(false);
  });

  it("handles satellite-only portfolio without division by zero", () => {
    const satOnly = referencePositions().filter((p) => p.allocRole === "satellite");

    const result = computeAllocation({
      positions: satOnly,
      cashAccounts: [],
      settings: DEFAULT_SETTINGS,
    });

    expect(result.coreTotalEur).toBe(0);
    expect(result.sleeves.rv.weightPct).toBe(0);
    expect(result.sleeves.rf.weightPct).toBe(0);
    expect(result.sleeves.gold.weightPct).toBe(0);
    expect(result.sleeves.btc.weightPct).toBe(0);
    expect(result.satellites.valueEur).toBeCloseTo(3617.37, 2);
    expect(result.investableEur).toBeCloseTo(3617.37, 2);
    expect(result.satellites.weightPct).toBeCloseTo(100, 2);
    expect(result.satellites.overCap).toBe(true);
    expect(result.btcExposure.directEur).toBe(0);
    expect(result.btcExposure.proxyEur).toBeCloseTo(235.8, 2);
    expect(result.btcExposure.totalEur).toBeCloseTo(235.8, 2);
  });

  it("computes partial emergency fund and ignores excluded cash accounts", () => {
    const result = computeAllocation({
      positions: [],
      cashAccounts: [
        makeCash({ id: "em", name: "Emergency", balance: 4000, cash_role: "emergency" }),
        makeCash({ id: "ex", name: "Excluded", balance: 5000, cash_role: "excluded" }),
      ],
      settings: DEFAULT_SETTINGS,
    });

    expect(result.emergency.targetEur).toBe(9000);
    expect(result.emergency.fundedEur).toBe(4000);
    expect(result.emergency.missingEur).toBe(5000);
    expect(result.investableCashEur).toBe(0);
    expect(result.sleeves.rf.valueEur).toBe(0);
    expect(result.coreTotalEur).toBe(0);
    expect(result.investableEur).toBe(0);

    const withLiquidity = computeAllocation({
      positions: [],
      cashAccounts: [
        makeCash({ id: "em", name: "Emergency", balance: 4000, cash_role: "emergency" }),
        makeCash({ id: "liq", name: "Liquidity", balance: 500, cash_role: "liquidity" }),
        makeCash({ id: "ex", name: "Excluded", balance: 5000, cash_role: "excluded" }),
      ],
      settings: DEFAULT_SETTINGS,
    });

    expect(withLiquidity.emergency.fundedEur).toBe(4000);
    expect(withLiquidity.emergency.missingEur).toBe(5000);
    expect(withLiquidity.investableCashEur).toBe(500);
    expect(withLiquidity.sleeves.rf.valueEur).toBe(500);
    expect(withLiquidity.coreTotalEur).toBe(500);
  });
});

describe("suggestContribution", () => {
  it("splits 1000 EUR on the spec reference dataset to gold and btc", () => {
    const allocation = computeAllocation({
      positions: referencePositions(),
      cashAccounts: referenceCash(),
      settings: DEFAULT_SETTINGS,
    });

    const split = suggestContribution(1000, allocation, DEFAULT_SETTINGS);

    expect(split).toEqual({
      rv: 0,
      rf: 0,
      gold: 531.04,
      btc: 468.96,
    });
    expect(split.rv + split.rf + split.gold + split.btc).toBeCloseTo(1000, 2);
  });

  it("returns zeros for zero or negative contributions", () => {
    const allocation = computeAllocation({
      positions: referencePositions(),
      cashAccounts: referenceCash(),
      settings: DEFAULT_SETTINGS,
    });

    expect(suggestContribution(0, allocation, DEFAULT_SETTINGS)).toEqual({
      rv: 0,
      rf: 0,
      gold: 0,
      btc: 0,
    });
    expect(suggestContribution(-50, allocation, DEFAULT_SETTINGS)).toEqual({
      rv: 0,
      rf: 0,
      gold: 0,
      btc: 0,
    });
  });

  it("returns zeros when core total is 0 and all target weights are 0", () => {
    const zeroSettings = {
      ...DEFAULT_SETTINGS,
      targetRv: 0,
      targetRf: 0,
      targetGold: 0,
      targetBtc: 0,
    };
    const allocation = computeAllocation({
      positions: [],
      cashAccounts: [],
      settings: zeroSettings,
    });

    expect(suggestContribution(1000, allocation, zeroSettings)).toEqual({
      rv: 0,
      rf: 0,
      gold: 0,
      btc: 0,
    });
  });

  it("covers all needs and distributes the remainder by target weights for a large contribution", () => {
    const allocation = computeAllocation({
      positions: referencePositions(),
      cashAccounts: referenceCash(),
      settings: DEFAULT_SETTINGS,
    });

    const split = suggestContribution(50000, allocation, DEFAULT_SETTINGS);

    // Every sleeve receives purchases in the second case (including previously over-weight rv)
    expect(split.rv).toBeCloseTo(19789.82, 2);
    expect(split.rf).toBeCloseTo(7673.23, 2);
    expect(split.gold).toBeCloseTo(10954.29, 2);
    expect(split.btc).toBeCloseTo(11582.66, 2);
    expect(split.rv + split.rf + split.gold + split.btc).toBeCloseTo(50000, 2);
  });

  it("assigns the rounding residual to the sleeve with the largest amount", () => {
    // Empty core with weights 40 / 30 / 30 / 0 and 100 EUR -> exact thirds?
    // Use weights 50 / 25 / 25 / 0 with 100.01 EUR -> 50.005, 25.0025, 25.0025
    // Rounded: 50.01, 25.00, 25.00 -> sum 100.01.
    // Better: 60 / 20 / 20 / 0 with 10.01 EUR -> 6.006 (601), 2.002 (200), 2.002 (200) -> 1001.
    // With 34 / 33 / 33 / 0 and 100 EUR: 34.00, 33.00, 33.00 -> exact.
    // With weights 50 / 25 / 25 / 0 and 0.03 EUR -> 0.015 (2c), 0.0075 (1c), 0.0075 (1c) -> sum 4c vs 3c, diff -1c goes to largest (rv: 2c -> 1c)!
    // Wait: let's also test +1c residual: weights 33.34 / 33.33 / 33.33 / 0 or 50 / 16.66 / 16.67 / 16.67?
    // Even simpler: empty core with target weights 70 / 10 / 10 / 10 and amount 0.04 EUR -> 0.028 (3c), 0.004 (0c), 0.004 (0c), 0.004 (0c) -> sum 3c vs 4c, diff +1c goes to largest (rv: 3c -> 4c)!
    const customSettings = {
      ...DEFAULT_SETTINGS,
      targetRv: 70,
      targetRf: 10,
      targetGold: 10,
      targetBtc: 10,
    };
    const allocation = computeAllocation({
      positions: [],
      cashAccounts: [],
      settings: customSettings,
    });

    const split = suggestContribution(0.04, allocation, customSettings);
    expect(split).toEqual({
      rv: 0.04,
      rf: 0,
      gold: 0,
      btc: 0,
    });
    expect(Math.round((split.rv + split.rf + split.gold + split.btc) * 100)).toBe(4);
  });
});
