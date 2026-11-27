export type Sleeve = "rv" | "rf" | "gold" | "btc";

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
