---
checkpoint_schema_version: 1
checkpoint_id: session-checkpoint-20260727-006
created_at: 2026-07-27T22:54:00+08:00
created_by: Governance Review Agent
status: completed
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
supersedes:
  path: workspace/checkpoints/history/2026-07-27-session-checkpoint-005.md
  sha256: 605872d575d1a038233c9961bf900fc1e0f4dffd201743693dcc9f931fe47fd9
---

# AI Quant Lab Session Checkpoint 006

## 目前階段

TMF 日盤雙策略 Experimental Paper 保持原狀，獨立夜盤 Experimental Paper 作業線已補齊並完成驗證。第一個完整夜盤週期預定於 2026-07-28 14:15 開始；夜盤策略可能輸出 `long`、`short` 或 `flat`，只有存在 submitted 委託或開放部位時才啟動五分鐘監控。

## 活動事實來源

- 夜盤 Decision：`workspace/decisions/2026-07-27-tmf-night-experimental-paper-activated.md`
  - SHA-256：`d1b77ed141c5ba684ecc7e898789a09d20f74f187b96bb63473d4055319f1a15`
- 夜盤 Context：`workspace/context/experimental-paper-tmf-night-1.0.0.yaml`
  - SHA-256：`45cb77fe73ab39624d8c9d9247628278761caa83b235dac82e0bc4a4737f2393`
- 夜盤 Protocol：`workspace/observations/protocols/tmf-night-price-shock-experimental-paper-v1.yaml`
  - SHA-256：`f0bd8cfb14dca456d1556558aa919fb5a8f9736ae487d2f10fa5c555d4f59578`
- Strategy State：`strategies/state/tmf-day-price-shock-night-reversal/0.1.0.json`
  - SHA-256：`519f231e69f1ed4b1c6d71d5b475820472207a3c9b3ce5d81d77938722211512`
- Qualification：`workspace/validation/experimental-paper/tmf-day-price-shock-night-reversal-0.1.0.yaml`
  - SHA-256：`8495b5cc1e17918ca814b4a5bc8d2bc4d362f43d631d3b3885a8019be3265fd1`
- 固定點影響重掃：`workspace/decision-impact-scans/tmf-night-session-track-20260727-final.yaml`
  - SHA-256：`5d7040f3eafaffffd2b68ae78e00bcd6291088acf6c59fe196642a0afd55f040`
- 完成 Run：`workspace/runs/2026-07-27-tmf-night-session-capability-completed.yaml`
  - SHA-256：`995766c4b8d309cb7d1c51c231a2b4ba53920b14342cd88a3d4ef59e76143779`
- Memory Index：`workspace/memory/indexes/2026-07-27/memory-index-232402315c687ade6662.json`
  - SHA-256：`b7cabc0cf8bba25255c7b327846b0ab042c6b8b1dd60bcfb9e3a034ea7502775`
- Repository Audit：`reports/audit/2026-07-27/audit-6e3aeae2d72f.json`
  - SHA-256：`352ae05fb58c9a6a67d0811f5e2a59110cc2eb5a33ed2c2b3719a3d562d93838`

## 本階段已完成

- Market CLI 可區分夜盤交易日與曆日，尚未到次日 05:00 時拒絕把當期夜盤當完整證據。
- Backtest／Signal CLI 新增凍結的夜盤價格衝擊反轉 Engine，避免讀取未來夜盤成交價。
- Strategy 已通過有限參數、成本、結構情境、完整性與確定性 Runtime 閘門，狀態為 `experimental_paper`。
- Risk Stress 已以 20 萬元、一口 TMF、3,000／4,000 元計畫損失邊界通過。
- Broker Paper 支援夜盤行情時段、午夜交易日映射、05:00 歸零及日夜共享帳戶 Snapshot。
- 已建立 14:15、15:00、曝險監控、04:55、05:10 五段夜盤 Automation。
- 零曝險時不持續輪詢；強制平倉、停損與 Kill Switch 不受成本觀測失敗阻擋。
- 233 項自動測試通過；Repository Audit 1,315 項檢查、0 個新失敗。

## 未完成與待前瞻證據

- 尚未自然產生第一筆夜盤非 `flat` Paper 委託，因此真實排程下的成交、未成交、滑價、停損、強制歸零與對帳仍待觀察。
- 基準歷史回測的空方子樣本為負，必須在 Paper 分方向監測。
- 永豐 TMF 實際費率仍待使用者向券商確認；不阻擋 Paper，但阻擋完整 Live 成本證據。
- 4 個稽核啟用前的歷史 Risk Evidence 缺口維持明確揭露，沒有新增缺口。

## 待人類決策

- 第一次 Live 日期與實際入金。
- 是否在額外驗證後開放跨 05:00、跨 Session 或週末持倉。
- 重大異常或達到重啟門檻後的恢復批准。

## 下一步

2026-07-28 14:15 由夜盤盤前 Automation 開始第一個完整 Experimental Paper 週期；若訊號為 `flat`，保留決策證據並維持曝險監控暫停；若訊號非 `flat`，依共享帳戶 Snapshot、Portfolio、Risk、Execution 與 Broker Paper 鏈執行，並於次日 05:00 前歸零。

## 不變的安全邊界

- 僅允許 Experimental Paper；Live、真實資金及正式券商委託維持關閉。
- Risk Tool 拒絕不可覆寫，Broker Tool 是唯一執行出口。
- 日盤與夜盤共用 200,000 元帳戶風險視角，全帳戶同時最多一口 TMF。
- 每筆正常計畫損失上限 3,000 元、絕對上限 4,000 元。
- 第一階段夜盤最晚 05:00 前歸零，不得持有至下一 Session 或週末。
- 本 Checkpoint 只作導航，不授予投資、Risk、Execution 或 Live 權限。

