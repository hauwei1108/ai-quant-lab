---
paths:
  - "frontend/**"
  - "scripts/dashboard*"
  - "internal/dashboard/**"
  - "cmd/aiql-dashboard/**"
---

# Dashboard 前端

- 技術棧是 React 19、Vite 7、TypeScript，樣式用一般 CSS（`frontend/src/styles.css`）。不要引入 Tailwind、shadcn、Next.js 或其他 UI 框架；新增依賴要固定版本並更新 `frontend/package-lock.json`。安裝用 `npm ci --ignore-scripts --prefix frontend`，不得執行未固定版本的 `npx`。
- 頁面放在 `frontend/src/workspace/pages/`，資料契約在 `frontend/contract/`。
- 驗證一律用 `node scripts/dashboard.mjs check`，它涵蓋 TypeScript、契約、Chromium UI 互動、Dashboard Go 測試、production build 與 artifact 檢查。本機預覽用 `node scripts/dashboard.mjs preview`，只使用合成 fixture，不連資料庫、Cloudflare Access 或 Broker。
- Go server（`internal/dashboard`、`cmd/aiql-dashboard`）負責 Cloudflare Access JWT 驗證、唯讀資料轉送與 mode 隔離，API 只接受 GET。production artifact 不得含 fixture 內容。
- 只要改動涉及認證、權限、秘密、寫入 Runtime 或交易狀態，就不是單純的 UI 修改：依其中風險最高的部分處理，先走 `plan-change`，回報完成前執行 `safety-reviewer`。
- 發布由 Owner 在 Paper 主機執行：從已 commit 並 push 的乾淨 checkout 建置 Dashboard 映像（`docker buildx build --file deploy/container/Dockerfile --target dashboard --load -t aiql-dashboard:local .`，以 `docker image inspect --format '{{.Id}}' aiql-dashboard:local` 取 image ID），再 `aiql-agent-paper release-dashboard <image>`（`docs/operations/paper-host.md`）。Dashboard 發布只檢查該版本、服務終態與 Paper 隔離，不會因此變成交易 Runtime 的完整 Operational Release。`node scripts/dashboard.mjs probe` 從外部確認公開網址的 `data_source`、上線版本、CSP 與登入牆；只發 GET、不帶憑證，看不到登入後的資料。
