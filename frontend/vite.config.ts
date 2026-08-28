import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "node:path";

const outputDirectory = process.env.AIQL_DASHBOARD_WEB_OUT_DIR
  ? path.resolve(process.env.AIQL_DASHBOARD_WEB_OUT_DIR)
  : path.resolve(__dirname, "../internal/dashboard/web");

export default defineConfig({
  plugins: [react()],
  base: "/",
  build: {
    outDir: outputDirectory,
    emptyOutDir: true,
    sourcemap: false,
    target: "es2022",
    rollupOptions: {
      output: {
        entryFileNames: "dashboard.js",
        assetFileNames: (assetInfo) => {
          if (assetInfo.name?.endsWith(".css")) return "dashboard.css";
          return "assets/[name][extname]";
        },
      },
    },
  },
});
