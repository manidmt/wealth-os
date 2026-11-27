import { describe, it, expect } from "vitest";
import { DEFAULT_SETTINGS } from "./allocation";
import { validateSettings } from "./allocation-api";

describe("validateSettings", () => {
  it("accepts default 65/10/12/13 settings", () => {
    expect(validateSettings(DEFAULT_SETTINGS)).toBeNull();
  });

  it("rejects target weights that do not sum to 100 with a message mentioning 100", () => {
    const msg = validateSettings({
      ...DEFAULT_SETTINGS,
      targetRv: 60,
      targetRf: 10,
      targetGold: 12,
      targetBtc: 13,
    });
    expect(msg).not.toBeNull();
    expect(msg).toContain("100");
  });

  it("accepts target weights within 0.01 sum tolerance and rejects outside it", () => {
    expect(
      validateSettings({
        ...DEFAULT_SETTINGS,
        targetRv: 65.005,
        targetRf: 10,
        targetGold: 12,
        targetBtc: 13,
      }),
    ).toBeNull();

    expect(
      validateSettings({
        ...DEFAULT_SETTINGS,
        targetRv: 65.01,
        targetRf: 10,
        targetGold: 12,
        targetBtc: 13,
      }),
    ).toBeNull();

    expect(
      validateSettings({
        ...DEFAULT_SETTINGS,
        targetRv: 64.99,
        targetRf: 10,
        targetGold: 12,
        targetBtc: 13,
      }),
    ).toBeNull();

    const tooHigh = validateSettings({
      ...DEFAULT_SETTINGS,
      targetRv: 65.02,
      targetRf: 10,
      targetGold: 12,
      targetBtc: 13,
    });
    expect(tooHigh).not.toBeNull();
    expect(tooHigh).toContain("100");

    const tooLow = validateSettings({
      ...DEFAULT_SETTINGS,
      targetRv: 64.98,
      targetRf: 10,
      targetGold: 12,
      targetBtc: 13,
    });
    expect(tooLow).not.toBeNull();
    expect(tooLow).toContain("100");
  });

  it("rejects negative target weights even if sum is 100", () => {
    const msg = validateSettings({
      ...DEFAULT_SETTINGS,
      targetRv: -5,
      targetRf: 80,
      targetGold: 12,
      targetBtc: 13,
    });
    expect(msg).not.toBeNull();
  });

  it("rejects ritualMonth outside 1..12", () => {
    expect(validateSettings({ ...DEFAULT_SETTINGS, ritualMonth: 13 })).not.toBeNull();
    expect(validateSettings({ ...DEFAULT_SETTINGS, ritualMonth: 0 })).not.toBeNull();
    expect(validateSettings({ ...DEFAULT_SETTINGS, ritualMonth: 1.5 })).not.toBeNull();
    expect(validateSettings({ ...DEFAULT_SETTINGS, ritualMonth: 12 })).toBeNull();
  });

  it("rejects satelliteCapPct outside 0..100", () => {
    expect(validateSettings({ ...DEFAULT_SETTINGS, satelliteCapPct: -1 })).not.toBeNull();
    expect(validateSettings({ ...DEFAULT_SETTINGS, satelliteCapPct: 101 })).not.toBeNull();
    expect(validateSettings({ ...DEFAULT_SETTINGS, satelliteCapPct: 0 })).toBeNull();
    expect(validateSettings({ ...DEFAULT_SETTINGS, satelliteCapPct: 100 })).toBeNull();
  });

  it("rejects negative emergencyTargetEur", () => {
    expect(validateSettings({ ...DEFAULT_SETTINGS, emergencyTargetEur: -1 })).not.toBeNull();
    expect(validateSettings({ ...DEFAULT_SETTINGS, emergencyTargetEur: 0 })).toBeNull();
  });

  it("rejects negative bandPts", () => {
    expect(validateSettings({ ...DEFAULT_SETTINGS, bandPts: -0.5 })).not.toBeNull();
    expect(validateSettings({ ...DEFAULT_SETTINGS, bandPts: 0 })).toBeNull();
  });
});
