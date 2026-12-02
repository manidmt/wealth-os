import { describe, expect, it } from "vitest";
import {
  isMissingWatchlistTableError,
  normalizeCik,
  normalizeWatchlistTicker,
  validateWatchlistInput,
} from "./watchlist-api";

describe("watchlist-api helpers", () => {
  it("normalizes tickers to trimmed uppercase", () => {
    expect(normalizeWatchlistTicker("  msft  ")).toBe("MSFT");
    expect(normalizeWatchlistTicker("asml.as")).toBe("ASML.AS");
  });

  it("pads valid SEC CIKs to 10 digits", () => {
    expect(normalizeCik("320193")).toBe("0000320193");
    expect(normalizeCik("0000789019")).toBe("0000789019");
    expect(normalizeCik("")).toBeNull();
    expect(normalizeCik("ABC")).toBeNull();
  });

  it("validates watchlist inputs cleanly", () => {
    expect(
      validateWatchlistInput({
        ticker: "MSFT",
        name: "Microsoft",
        assetClass: "stock",
        targetBuyPrice: 380,
        currency: "USD",
        cik: "789019",
      }),
    ).toBeNull();

    expect(
      validateWatchlistInput({
        ticker: "MSFT",
        name: "Microsoft",
        assetClass: "stock",
        targetBuyPrice: -5,
        currency: "USD",
      }),
    ).toMatch(/mayor que 0/);

    expect(
      validateWatchlistInput({
        ticker: "bad ticker!",
        name: "X",
        assetClass: "stock",
        targetBuyPrice: null,
        currency: "USD",
      }),
    ).toMatch(/no válidos/);
  });

  it("recognizes PostgREST missing-table errors for graceful local fallback", () => {
    expect(
      isMissingWatchlistTableError({
        code: "PGRST205",
        message: "Could not find the table 'public.watchlist_items' in the schema cache",
      }),
    ).toBe(true);
    expect(isMissingWatchlistTableError({ code: "23505", message: "duplicate key" })).toBe(false);
  });
});
