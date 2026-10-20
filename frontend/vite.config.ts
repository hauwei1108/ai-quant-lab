import { defineConfig, type UserConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "node:path";
import { readFileSync } from "node:fs";

const outputDirectory = process.env.AIQL_DASHBOARD_WEB_OUT_DIR
  ? path.resolve(process.env.AIQL_DASHBOARD_WEB_OUT_DIR)
  : path.resolve(__dirname, "../internal/dashboard/web");

// esbuild strips ordinary comments when minifying, so the third-party notices
// that ship inside dashboard.js are emitted as a /*! banner, which it keeps.
// The text comes from the installed packages (echarts NOTICE, zrender LICENSE)
// so an upgrade cannot leave a stale notice; verify-dashboard-artifact.mjs
// asserts every line of both files survives in the bundle.
const installed = (file: string) => readFileSync(path.resolve(__dirname, "node_modules", file), "utf8");
const commented = (text: string) => text.trimEnd().split(/\r?\n/).map((line) => (" * " + line).trimEnd()).join("\n");
const echartsVersion = (JSON.parse(installed("echarts/package.json")) as { version: string }).version;
const thirdPartyNotice = [
  `/*! Apache ECharts ${echartsVersion} (https://echarts.apache.org) - Apache-2.0 License`,
  " * Licensed under the Apache License, Version 2.0: https://www.apache.org/licenses/LICENSE-2.0",
  commented(installed("echarts/NOTICE")),
  " *",
  " * ZRender (https://github.com/ecomfe/zrender), bundled with ECharts - BSD-3-Clause License",
  commented(installed("zrender/LICENSE")),
  " */",
].join("\n");

export default defineConfig(async ({ command, mode }): Promise<UserConfig> => ({
  envDir: false,
  plugins: [react(), ...(command === "serve" && mode === "fixture" ? [(await import("./preview/plugin")).fixturePreview()] : [])],
  base: "/",
  // Vite defaults esbuild to legalComments: "none", which would drop the banner.
  esbuild: { legalComments: "inline" },
  build: {
    outDir: outputDirectory,
    emptyOutDir: true,
    sourcemap: false,
    target: "es2022",
    // Go embeds exactly dashboard.js, dashboard.css and index.html: no CSS
    // chunks, no lazy chunks, and no asset may be inlined or emitted beside them.
    cssCodeSplit: false,
    assetsInlineLimit: 0,
    chunkSizeWarningLimit: 1100,
    rollupOptions: {
      output: {
        entryFileNames: "dashboard.js",
        inlineDynamicImports: true,
        banner: thirdPartyNotice,
        assetFileNames: (assetInfo) => {
          if (assetInfo.name?.endsWith(".css")) return "dashboard.css";
          return "assets/[name][extname]";
        },
      },
    },
  },
}));
