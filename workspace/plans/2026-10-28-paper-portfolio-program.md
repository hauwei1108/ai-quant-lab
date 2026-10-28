# 方案：Paper 多策略改善（四項一起做）

狀態：**草案，等 Owner 核准**。本檔是 plan-change 方案，不是 Decision，不授予任何 Paper／Live、Risk、Broker 或部署權限。第 4 項要提高口數上限的部分，另需 Owner 在 `workspace/decisions/` 的版本化 Decision（§5）。

來源：2026-10-28 Owner 接受 5 項 Paper 改善建議，先說「你的建議我都接受」，再說「另外三個一起做」。本檔是四個工作項的總方案與順序；第 1 項的細節在 `2026-10-28-per-strategy-shadow-ledger.md`。

## 1. 目標與完成條件

一句話目標：讓 Paper 從「每天 AI 挑一個只做盤整的策略」變成「每個策略都有自己的紀錄與停用線、名單涵蓋多頭與空頭、多個策略可以同時在一個帳戶以淨部位方式跑」，而且每一步都不新增下單路徑、不越過 Owner 定的口數上限。

| 工作項 | 可觀察的完成條件 |
| --- | --- |
| A 影子帳本（#163 原方案） | 每個交易日每個名單策略一筆影子紀錄；主機跑過 1 個真實交易日 |
| B 各策略自動停用（#165） | 每個策略有事前凍結的停用條件；觸發時只有那個策略被移出名單，其他照跑；恢復只能由 Owner |
| C 多頭／空頭策略（#164） | 至少 1 個 Bull、1 個 Bear 的 TMF 日盤策略通過暫定 Paper 准入並進名單 |
| D 淨部位組合與依風險分配（#166） | 多個策略同時輸出目標部位，中間層加總成帳戶淨部位，只下差額；口數由風險預算決定；Owner Decision 定上限前，Runtime 的行為與現在完全相同 |

## 2. 已知事實

- 盤前選擇者是 AI（Codex，`workspace/automation/selector/paper-selector-2.0.0.json`），挑一個 eligible 候選或 cash；Runtime 只對被選中的策略算訊號。
- 「1 口」寫死在多處：`internal/agentpaper/decision.go:154`（Decision 限額）、`context.go:371`（安全契約 `maximum_contracts: 1`、`absolute_paper_cap_twd: 4000`）、`paper-day-plan-3.0.0.yaml`（`maximum_total_contracts: 1`）、`rules/tmf-multi-day-paper-1.0.0.yaml`（帳戶最多 2 口：日盤 1 + 多日 1）。
- 名單上限：`provisional_paper` 最多 7 個，FIFO，不以短期績效淘汰（`rules/strategy-lifecycle.md`）。目前沒有任何單一策略的自動停用機制；只有安全終態不明時整個 Paper 暫停（`rules/experimental-paper-fast-path.md`）。
- 已登錄但還在 `idea` 階段、可直接走 Development 重跑的 Bull 候選：`tmf-bull-slow-dual-moving-average-regime-specialist` 0.1.0（Bull、只做多）、`tmf-prior-day-volume-confirmed-return-long-only` 0.1.0（三種行情、只做多）。**沒有任何 Bear 的 TMF 策略**，要新開研究批次。
- `policylease` 已有 `StrategyAllocation.WeightBPS`（多策略權重，總和 ≤ 10000），目前只用單一策略 10000。這是 D 可沿用的種子，但 Risk、Execution、Reconciliation 都只認「1 口、一個策略」。
- 准入路徑（Development 重跑 → evidence → provisional-candidate → assess → register → admit-provisional）10/28 剛為類股 0.1.2 走過一遍，可直接複用。

## 3. 順序與相依

```
A 影子帳本 ──┬──> B 自動停用（讀影子＋實際紀錄）
             └──> D 的活化決定要看 A 累積的數字
C 多頭／空頭策略（研究，與 A、B 並行；主機重跑由 Owner 操作）
D 淨部位組合（程式可先寫，行為受 Context 控制；活化需 Decision）
```

- 第一批 Release：A + B（同一個映像）。
- 第二批：C 的 Bull 候選准入（Bear 看研究結果，可能較晚）。
- 第三批：D 的程式上線，但 Context 維持 `portfolio_mode: single_selection`、1 口，行為不變。
- D 活化（切到 `net_position`、提高口數）：Owner 看 A 累積 1 到 2 個月的數字後簽 Decision，再一次 Release。

## 4. 各項設計（最小必要）

### A 影子帳本

見 `2026-10-28-per-strategy-shadow-ledger.md`。

### B 各策略自動停用

- 停用條件寫在策略的 hypothesis `execution_contract`，和其他執行契約一樣凍結、綁 SHA。第一版只用兩條、都可從回測算出：
  1. 實際＋影子合併的最大回撤 ≥ 回測最大回撤的 2 倍；
  2. 連續虧損筆數 ≥ 回測最長連虧 + 3。
- 07:45 每日回顧算完影子紀錄後檢查；觸發就在 Runtime SQLite 寫一筆 `strategy_suspension`（策略、版本、原因、依據的紀錄 hash）。
- `previewDailyRoster` 與 `VerifyDailyStrategyEligibility` 讀這張表，被停用的策略標 `eligible=false, reason=auto_suspended`，AI 選擇者就不能選它；影子帳本照算，方便事後判斷停得對不對。
- 恢復：只能由 Owner 新版本（新 SHA 自然不受舊停用影響）或 `aiql-agent-paper resume-strategy <id> <version>`（新命令，Owner 執行）。
- 不碰 Risk、Broker、Execution；屬於 Paper 控制變更，跑 `safety-reviewer`。

### C 多頭／空頭策略

- Bull：直接用既有 `tmf-bull-slow-dual-moving-average-regime-specialist` 0.1.0 走 Development 重跑與准入；不通過門檻就用 `tmf-prior-day-volume-confirmed-return-long-only`。
- Bear：新研究批次。先從已在 Sideway／Bull 驗證過的機制找「反向」版本（例如 TX 的 prior-day return continuation 在 Bear 的空方），依 `strategy-research` skill 事前宣告假設、trial 數與門檻，不做參數搜尋。可能的結果包括「找不到」，那就記錄淘汰，不硬湊。
- 准入門檻不放寬：同 `rules/provisional-paper-admission-1.0.0.yaml`。

### D 淨部位組合與依風險分配

- Context 新欄位 `portfolio_mode`（`single_selection` 預設 | `net_position`）、`maximum_total_contracts`（現有欄位，值由 Decision 定）、`risk_budget_fraction`（每個策略每筆最多虧帳戶的比例，例如 0.005）。Runtime 驗證這些欄位必須對應到 `workspace/decisions/` 的 Decision SHA，否則拒絕。
- `net_position` 時：每個 eligible 策略都算訊號，輸出想要的方向與口數（口數 = min(風險預算 ÷ 停損距離 ÷ 每點 10 元, 策略自己的 `maximum_contracts`)）；組合層加總成目標淨部位，截到 `maximum_total_contracts`；Execution 只下現有部位與目標的差額；Risk Tool 改核「帳戶總曝險」而不是「單一策略 1 口」。
- 多空互抵的部分不下單、不付成本，但每個策略在影子帳本仍各自記自己的虛擬成交。
- 日盤 13:43 歸零、13:44 安全檢查、對帳規則不變。
- `single_selection` 時所有新程式不生效，Decision、Risk、Execution 與現在逐位元相同，用既有測試證明。
- 屬於 Risk、Execution、Reconciliation 變更：`safety-reviewer` 必跑；活化前 Owner 另起獨立審查（依 2026-10-19 決定，這一項接近 Live 等級的風險變更）。

## 5. 需要 Owner 決定的事

1. 核准本方案（合併本 PR）。
2. **D 活化的 Decision**（之後另提，不在本 PR）：`maximum_total_contracts` 從 1 提高到多少（建議 2，對應 20 萬帳戶每筆 0.5% 到 1% 的風險預算）、`portfolio_mode` 切換日期、`risk_budget_fraction`。這是 Risk 硬上限，只能由版本化 Decision 授予；建議等 A 累積 1 到 2 個月數字再簽。
3. C 的 Bear 研究如果找不到通過門檻的策略，就停在「淘汰紀錄」，不另外找。

## 6. 驗證

- A、B：單元測試＋一致性測試＋`safety-reviewer`；主機 1 個交易日。
- C：Development 重跑的 baseline／stress 門檻；准入鏈的既有驗證。
- D：（1）`single_selection` 下所有既有 Paper 測試不改預期值全過；（2）`net_position` 的加總、截斷、差額下單、多空互抵、Risk 總曝險各有測試；（3）`safety-reviewer`；（4）活化前 Owner 獨立審查。

## 7. 估工

| 項 | Agent 開發 | Owner 主機／等待 | 觀察 |
| --- | --- | --- | --- |
| A | 1 到 2 天 | 1 次 Release（約 30 分鐘） | 1 交易日 |
| B | 1 到 2 天 | 與 A 同一次 Release | 需要有策略真的觸發才算觀察到 |
| C Bull | 1 天 | Development 重跑約 1 小時 | 進名單後 1 交易日 |
| C Bear | 3 到 5 天研究，結果 `UNKNOWN` | Development 重跑約 1 小時 | 同上 |
| D | 5 到 8 天 | 1 次 Release；活化另 1 次 | 活化後至少 5 交易日 |

總計 Agent 開發約 11 到 18 天，分四個 PR 批次，每批各自可驗證、可回滾。

## 8. Rollback

每一批都是獨立 Release，出問題就 `migrate-daily` 回前一版。D 在 `single_selection` 下不改行為；活化後要回滾，改 Context 回 `single_selection` 並 Release。
