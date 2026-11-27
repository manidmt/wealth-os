import type { CashAccount } from "./cash";
import type { PortfolioPosition } from "./portfolio-api";

export type Sleeve = "rv" | "rf" | "gold" | "btc";

export const SLEEVES: readonly Sleeve[] = ["rv", "rf", "gold", "btc"] as const;

export type AllocationSettings = {
  targetRv: number;
  targetRf: number;
  targetGold: number;
  targetBtc: number;
  satelliteCapPct: number;
  emergencyTargetEur: number;
  bandPts: number;
  ritualMonth: number;
};

export const DEFAULT_SETTINGS: AllocationSettings = {
  targetRv: 65,
  targetRf: 10,
  targetGold: 12,
  targetBtc: 13,
  satelliteCapPct: 15,
  emergencyTargetEur: 9000,
  bandPts: 5,
  ritualMonth: 1,
};

export type SleeveStatus = "ok" | "over" | "under";

export type SleeveAllocation = {
  valueEur: number;
  weightPct: number;
  targetPct: number;
  devPts: number;
  status: SleeveStatus;
};

export type AllocationResult = {
  emergency: {
    targetEur: number;
    fundedEur: number;
    missingEur: number;
  };
  investableCashEur: number;
  sleeves: Record<Sleeve, SleeveAllocation>;
  coreTotalEur: number;
  satellites: {
    valueEur: number;
    weightPct: number;
    capPct: number;
    overCap: boolean;
    positions: PortfolioPosition[];
  };
  investableEur: number;
  btcExposure: {
    directEur: number;
    proxyEur: number;
    totalEur: number;
    pctOfInvestable: number;
  };
  unclassified: PortfolioPosition[];
};

function targetPctBySleeve(settings: AllocationSettings): Record<Sleeve, number> {
  return {
    rv: settings.targetRv,
    rf: settings.targetRf,
    gold: settings.targetGold,
    btc: settings.targetBtc,
  };
}

function sleeveStatus(devPts: number, bandPts: number): SleeveStatus {
  if (Math.abs(devPts) <= bandPts) return "ok";
  return devPts > bandPts ? "over" : "under";
}

/** Compute core-satellite allocation, emergency cushion, and BTC exposure. */
export function computeAllocation(input: {
  positions: PortfolioPosition[];
  cashAccounts: CashAccount[];
  settings: AllocationSettings;
}): AllocationResult {
  const { positions, cashAccounts, settings } = input;

  let emergencyBalance = 0;
  let liquidityBalance = 0;
  for (const account of cashAccounts) {
    if (account.cash_role === "emergency") {
      emergencyBalance += account.balance;
    } else if (account.cash_role === "liquidity") {
      liquidityBalance += account.balance;
    }
  }

  const targetEur = Math.max(0, settings.emergencyTargetEur);
  const fundedEur = Math.max(0, Math.min(targetEur, emergencyBalance));
  const missingEur = Math.max(0, targetEur - fundedEur);
  const investableCashEur = Math.max(0, emergencyBalance - fundedEur) + liquidityBalance;

  const sleeveValues: Record<Sleeve, number> = {
    rv: 0,
    rf: investableCashEur,
    gold: 0,
    btc: 0,
  };
  const satellitePositions: PortfolioPosition[] = [];
  const unclassified: PortfolioPosition[] = [];
  let satellitesValueEur = 0;
  let proxyEur = 0;

  for (const pos of positions) {
    if (pos.allocRole === "core" && pos.allocSleeve !== null) {
      sleeveValues[pos.allocSleeve] += pos.marketValueEur;
      if (pos.btcProxy && pos.allocSleeve !== "btc") {
        proxyEur += pos.marketValueEur;
      }
    } else if (pos.allocRole === "satellite") {
      satellitePositions.push(pos);
      satellitesValueEur += pos.marketValueEur;
      if (pos.btcProxy) {
        proxyEur += pos.marketValueEur;
      }
    } else {
      unclassified.push(pos);
    }
  }

  const coreTotalEur =
    sleeveValues.rv + sleeveValues.rf + sleeveValues.gold + sleeveValues.btc;

  const targets = targetPctBySleeve(settings);
  const sleeves = {} as Record<Sleeve, SleeveAllocation>;
  for (const sleeve of SLEEVES) {
    const valueEur = sleeveValues[sleeve];
    const weightPct = coreTotalEur > 0 ? (valueEur / coreTotalEur) * 100 : 0;
    const targetPct = targets[sleeve];
    const devPts = weightPct - targetPct;
    sleeves[sleeve] = {
      valueEur,
      weightPct,
      targetPct,
      devPts,
      status: sleeveStatus(devPts, settings.bandPts),
    };
  }

  const investableEur = coreTotalEur + satellitesValueEur;
  const satWeightPct = investableEur > 0 ? (satellitesValueEur / investableEur) * 100 : 0;

  const directEur = sleeveValues.btc;
  const btcTotalEur = directEur + proxyEur;
  const btcPctOfInvestable = investableEur > 0 ? (btcTotalEur / investableEur) * 100 : 0;

  return {
    emergency: {
      targetEur,
      fundedEur,
      missingEur,
    },
    investableCashEur,
    sleeves,
    coreTotalEur,
    satellites: {
      valueEur: satellitesValueEur,
      weightPct: satWeightPct,
      capPct: settings.satelliteCapPct,
      overCap: satWeightPct > settings.satelliteCapPct,
      positions: satellitePositions,
    },
    investableEur,
    btcExposure: {
      directEur,
      proxyEur,
      totalEur: btcTotalEur,
      pctOfInvestable: btcPctOfInvestable,
    },
    unclassified,
  };
}

/** Suggest a buy-only contribution split in EUR rounded to cents. */
export function suggestContribution(
  amountEur: number,
  allocation: AllocationResult,
  settings: AllocationSettings,
): Record<Sleeve, number> {
  const zero: Record<Sleeve, number> = { rv: 0, rf: 0, gold: 0, btc: 0 };
  if (!Number.isFinite(amountEur)) return zero;

  const totalCents = Math.round(amountEur * 100);
  if (totalCents <= 0) return zero;

  const targets = targetPctBySleeve(settings);
  const totalTarget = targets.rv + targets.rf + targets.gold + targets.btc;
  if (totalTarget <= 0) return zero;

  const amount = totalCents / 100;
  const postCore = allocation.coreTotalEur + amount;

  const need: Record<Sleeve, number> = { rv: 0, rf: 0, gold: 0, btc: 0 };
  let sumNeed = 0;

  for (const sleeve of SLEEVES) {
    if (allocation.sleeves[sleeve].status === "over") continue;
    const targetVal = (targets[sleeve] / totalTarget) * postCore;
    const sleeveNeed = Math.max(0, targetVal - allocation.sleeves[sleeve].valueEur);
    need[sleeve] = sleeveNeed;
    sumNeed += sleeveNeed;
  }

  const raw: Record<Sleeve, number> = { rv: 0, rf: 0, gold: 0, btc: 0 };
  if (sumNeed >= amount && sumNeed > 0) {
    for (const sleeve of SLEEVES) {
      raw[sleeve] = amount * (need[sleeve] / sumNeed);
    }
  } else {
    const rest = amount - sumNeed;
    for (const sleeve of SLEEVES) {
      raw[sleeve] = need[sleeve] + rest * (targets[sleeve] / totalTarget);
    }
  }

  const cents: Record<Sleeve, number> = { rv: 0, rf: 0, gold: 0, btc: 0 };
  let sumCents = 0;
  let largestSleeve: Sleeve = "rv";
  let largestRawCents = -1;

  for (const sleeve of SLEEVES) {
    const rawCents = raw[sleeve] * 100;
    const rounded = Math.round(rawCents);
    cents[sleeve] = rounded;
    sumCents += rounded;
    if (rawCents > largestRawCents) {
      largestRawCents = rawCents;
      largestSleeve = sleeve;
    }
  }

  cents[largestSleeve] += totalCents - sumCents;

  return {
    rv: cents.rv / 100,
    rf: cents.rf / 100,
    gold: cents.gold / 100,
    btc: cents.btc / 100,
  };
}
