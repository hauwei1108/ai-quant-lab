---
decision_schema_version: 1
decision_id: dashboard-cloudflare-access-20261030
date: 2026-10-30
owner: Repository Owner
status: approved
decision_source: On 2026-10-30 09:59 Taipei, while the Dashboard was being installed on the rebuilt Paper host, the Owner said in the project thread "我想改成 用cloudflare的 sso就像加密貨幣那個專案一樣".
supersedes_in_part: readonly-web-dashboard-20260828
authority_effect: no_change_to_paper_or_live_authority
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# Paper Dashboard 改用 Cloudflare Access 登入

## Owner 決定（2026-10-30）

1. Paper Dashboard 的登入改用 Cloudflare Access（SSO），和 crypto-quant-lab 的 FreqUI 一樣。Google OAuth 登入（`/auth/google`、session cookie、`DASHBOARD_GOOGLE_OAUTH` 秘密檔）全部移除。
2. 對外入口不變：Cloudflare Tunnel `ai-quant-lab-dashboard` 的 `https://paper.aiquantstack.com` 指向主機 `127.0.0.1:8088`。不開 EC2 inbound，也不改 Security Group。
3. Access application 只允許 Owner 的 email。

## 做法

- Cloudflare Access 在邊緣登入，通過的請求會帶上 Access 簽的 JWT（`Cf-Access-Jwt-Assertion`）。
- Dashboard 對頁面和每個 `/api/*` 都重新驗證這個 JWT：
  - RS256 簽章，用 `https://<team>.cloudflareaccess.com/cdn-cgi/access/certs` 的公開金鑰核對；
  - `iss` 必須是該 team；
  - `aud` 必須包含這個 application 的 AUD；
  - 必須在有效期內；
  - `email` 必須等於 Owner email。
- 不符的請求：頁面回 403，API 回 401。所以沒經過 Access 的請求（例如主機上的其他程序或 port forwarding）拿不到資料。
- `/healthz` 和靜態檔不需要登入，這和原本相同。
- 設定檔 `/etc/aiql/secrets/DASHBOARD_CLOUDFLARE_ACCESS` 由 Owner 放置。內容是 team 網域、AUD 和 Owner email，都不是秘密，Dashboard 也不再持有任何登入秘密。它和其他主機設定一樣，經 stdin 交給容器。
- Dashboard 容器需要對外 HTTPS，用來讀 Access 公開金鑰：
  - 原本已是 bridge 網路，可以對外；
  - 未知的 key id 每 30 秒最多觸發一次重新讀取。
- `node scripts/dashboard.mjs probe` 改為檢查匿名請求在每個路徑都被 Access 擋下。健康狀態改看主機 `status` 的 `dashboard.health`，資料用 `dashboard-read` 讀取。

## 效果與 Owner 要做的事

1. 合併實作 PR。
2. 在 Cloudflare 建 Access application：網域 `paper.aiquantstack.com`，只允許 Owner email。
3. 主機放設定檔，建置 Dashboard 映像，然後執行 `release-dashboard`（`docs/operations/paper-host.md`「看 Dashboard」）。
4. 把 tunnel 副本從 crypto 實盤機（43.212.198.175）移到 Paper 主機。

## 已知風險

- Access 的 application 或 policy 設錯時，Dashboard 仍會拒絕 AUD 或 email 不符的請求，資料不會外流，只是頁面打不開。
- Cloudflare 的公開金鑰讀不到時，新的 JWT 無法驗證，Dashboard 會拒絕請求，不會放行。

## 狀態

- 2026-10-30：決定。
- 2026-10-30 11:10（台北）：主機生效。實作 PR #197 與映像修正 PR #198 合併；Owner 放置設定檔、在 Paper 主機建置映像並 `release-dashboard`（`status` 的 `dashboard.health` 為 healthy）；tunnel 副本改在 Paper 主機（cloudflared 2026.10.6），crypto 實盤機上的 Dashboard 副本 `cloudflared.service` 已停用（FreqUI 的 `cloudflared-freqtrade.service` 不變）。Owner 經 Access 登入 paper.aiquantstack.com，看到 Paper 主機當日資料。`node scripts/dashboard.mjs probe` 未在本沙箱執行（對外連線被 proxy 擋），`not_observed`。
