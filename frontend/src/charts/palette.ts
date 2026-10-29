import { useMemo } from "react";
import { useSettings } from "../settings";

// Chart colours are read from the same CSS variables as the page, so the
// theme and the Taiwan P&L convention (profit red, loss green) are defined once.
export interface ChartPalette {
  ink: string;
  muted: string;
  line: string;
  lineStrong: string;
  /** Tooltips and pointer labels: one step above the panel. */
  surface: string;
  /** The panel itself, behind labels drawn over the plot. */
  panel: string;
  /** Teal: decision signals and the selected range; never a P&L colour. */
  accent: string;
  price: string;
  /** Amber: the protective stop. */
  warn: string;
  pnlUp: string;
  pnlDown: string;
  /** FreqUI's trade pins: blue for a long trade, purple for a short one. */
  fillLong: string;
  fillShort: string;
  bandDay: string;
  bandNight: string;
  holding: string;
  zoomFill: string;
  /** The page's sans-serif stack (no web fonts under the CSP). */
  font: string;
}

const variables: Record<keyof ChartPalette, string> = {
  ink: "--ink",
  muted: "--muted",
  line: "--line",
  lineStrong: "--line-strong",
  surface: "--surface-raised",
  panel: "--surface",
  accent: "--accent",
  price: "--chart-price",
  warn: "--warn",
  pnlUp: "--pnl-up",
  pnlDown: "--pnl-down",
  fillLong: "--fill-long",
  fillShort: "--fill-short",
  bandDay: "--chart-band-day",
  bandNight: "--chart-band-night",
  holding: "--chart-holding",
  zoomFill: "--chart-zoom",
  font: "--font-sans",
};

// Used only if the stylesheet did not load (an empty variable would draw invisible
// charts); the dark values mirror :root in styles.css.
const fallback: ChartPalette = {
  ink: "#e6e6e6",
  muted: "#a6a6a6",
  line: "#2c2c2c",
  lineStrong: "#454545",
  surface: "#1f1f1f",
  panel: "#121212",
  accent: "#2bb3c8",
  price: "#d4d4d4",
  warn: "#e0a526",
  pnlUp: "#ff5c61",
  pnlDown: "#2ecc8f",
  fillLong: "#4d8dff",
  fillShort: "#c05cff",
  bandDay: "rgba(255, 255, 255, 0.03)",
  bandNight: "rgba(255, 255, 255, 0.07)",
  holding: "rgba(43, 179, 200, 0.075)",
  zoomFill: "rgba(43, 179, 200, 0.18)",
  font: "system-ui, sans-serif",
};

export function readPalette(): ChartPalette {
  const style = getComputedStyle(document.documentElement);
  const palette = {} as ChartPalette;
  for (const key of Object.keys(variables) as Array<keyof ChartPalette>) {
    palette[key] = style.getPropertyValue(variables[key]).trim() || fallback[key];
  }
  return palette;
}

export function useChartPalette(): ChartPalette {
  const { resolvedTheme } = useSettings();
  // resolvedTheme is the cache key: the data-theme attribute is already applied.
  return useMemo(readPalette, [resolvedTheme]);
}

/** Taiwan convention: profit red, loss green; zero or unknown stays neutral. */
export function pnlColor(palette: ChartPalette, value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value) || value === 0) return palette.muted;
  return value > 0 ? palette.pnlUp : palette.pnlDown;
}

/** The per-strategy series colours (--series-1…6); a seventh strategy reuses the first. */
export const seriesColorCount = 6;
const seriesFallback = ["#4d8dff", "#e0a526", "#c05cff", "#2bb3c8", "#9aa5ff", "#c9b458"];

export function useSeriesColors(): string[] {
  const { resolvedTheme } = useSettings();
  return useMemo(() => {
    const style = getComputedStyle(document.documentElement);
    return seriesFallback.map((fallbackColor, index) => style.getPropertyValue("--series-" + (index + 1)).trim() || fallbackColor);
  }, [resolvedTheme]);
}
