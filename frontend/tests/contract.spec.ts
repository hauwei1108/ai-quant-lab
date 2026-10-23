import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { assertHistoricalDayResponse, assertPortfolioPositionsResponse, type DashboardContractFixture } from "../src/contract";
import { expect, test } from "./support";

// The validators fail closed on an inconsistent withheld mark, and must not turn a
// valid production response into a page error: every combination is tried both ways.

const fixture = JSON.parse(readFileSync(fileURLToPath(new URL("../contract/dashboard-read-model-v2.json", import.meta.url)), "utf8")) as DashboardContractFixture;
const reasons = ["pending_order", "no_snapshot", "snapshot_after_now", "snapshot_stale", "session_close_not_covered", "calendar_unavailable"] as const;
const accepts = (check: () => void) => {
  try {
    check();
    return true;
  } catch {
    return false;
  }
};

test("a position's mark_reason, mark_captured_at and mark_basis are accepted exactly when consistent", () => {
  let accepted = 0;
  for (const reason of [null, ...reasons]) {
    for (const unrealized of [null, 1000]) {
      for (const captured of [null, "2026-08-26T09:04:00+08:00"]) {
        for (const basis of [null, "account_snapshot", "observation"]) {
          const day = structuredClone(fixture.historical_day);
          Object.assign(day.session.position, { mark_reason: reason, unrealized_pnl_twd: unrealized, mark_captured_at: captured, mark_basis: basis });
          // A withheld value has no number, and a mark has both its time and its kind.
          const valid = (reason === null || unrealized === null) && (captured === null) === (basis === null);
          expect(accepts(() => assertHistoricalDayResponse(day)), JSON.stringify({ reason, unrealized, captured, basis })).toBe(valid);
          if (valid) accepted++;
        }
      }
    }
  }
  expect(accepted).toBeGreaterThan(0);
  for (const [key, value] of [["mark_reason", "stale"], ["mark_reason", ""], ["mark_basis", "snapshot"], ["mark_captured_at", 0]] as const) {
    const day = structuredClone(fixture.historical_day);
    Object.assign(day.position.position, { unrealized_pnl_twd: null, [key]: value });
    expect(accepts(() => assertHistoricalDayResponse(day)), key + "=" + JSON.stringify(value)).toBe(false);
  }
  for (const key of ["mark_reason", "mark_captured_at", "mark_basis"]) {
    const day = structuredClone(fixture.historical_day);
    delete (day.today.position as unknown as Record<string, unknown>)[key];
    expect(accepts(() => assertHistoricalDayResponse(day)), "without " + key).toBe(false);
  }
});

test("the positions account's unrealized_reason is accepted exactly when it fits unrealized_status", () => {
  const allowed: Record<string, ReadonlyArray<string | null>> = {
    known: [null],
    zero_flat: [null],
    last_session_mark: [null],
    stale: ["snapshot_stale", "session_close_not_covered"],
    unknown: [null, "pending_order", "no_snapshot", "snapshot_after_now", "calendar_unavailable"],
  };
  for (const [status, valid] of Object.entries(allowed)) {
    for (const reason of [null, ...reasons, "stale"]) {
      const positions = structuredClone(fixture.portfolio_positions);
      Object.assign(positions.account, { unrealized_status: status, unrealized_reason: reason });
      expect(accepts(() => assertPortfolioPositionsResponse(positions)), status + " " + reason).toBe(valid.includes(reason));
    }
  }
  const missing = structuredClone(fixture.portfolio_positions);
  delete (missing.account as unknown as Record<string, unknown>).unrealized_reason;
  expect(accepts(() => assertPortfolioPositionsResponse(missing))).toBe(false);
  for (const value of [fixture.portfolio_positions, ...fixture.portfolio_positions_cases]) expect(accepts(() => assertPortfolioPositionsResponse(value))).toBe(true);
});
