import { useMemo } from "react";
import { useSettings } from "../settings";

// Chart colours are read from the same CSS variables as the page, so the
// theme and the Taiwan P&L convention (profit red, loss green) are defined once.
export interface ChartPalette {
  ink: string;
  muted: string;
  line: string;
  lineStrong: string;
  surface: string;
  accent: string;
  paper: string;
  warn: string;
  pnlUp: string;
  pnlDown: string;
}

const variables: Record<keyof ChartPalette, string> = {
  ink: "--ink",
  muted: "--muted",
  line: "--line",
  lineStrong: "--line-strong",
  surface: "--surface-raised",
  accent: "--accent",
  paper: "--paper",
  warn: "--warn",
  pnlUp: "--pnl-up",
  pnlDown: "--pnl-down",
};

// Used only if the stylesheet did not load (an empty variable would draw invisible
// charts); the dark values mirror :root in styles.css.
const fallback: ChartPalette = {
  ink: "#e7eef0",
  muted: "#9bacb1",
  line: "#25353b",
  lineStrong: "#38505a",
  surface: "#19242a",
  accent: "#58b8dc",
  paper: "#e1ae5b",
  warn: "#d9b44a",
  pnlUp: "#ff5c61",
  pnlDown: "#2ecc8f",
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
