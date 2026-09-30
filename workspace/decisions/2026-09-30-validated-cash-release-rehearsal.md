---
decision_schema_version: 1
decision_id: validated-cash-release-rehearsal-20260930
created_at: 2026-09-30T08:15:00+08:00
owner: AI Hedge Fund Manager
status: approved_in_implementation
impact_scan_status: completed
unresolved_items: 0
decision_type: bounded_portfolio_paper_release_rehearsal
decision_source: Owner 在私人 Thread 選擇允許經核對的空手通過零委託發版演練
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# 經核對的 cash 發版演練

此決定補充 `2026-09-23-tmf-regime-v2-direct-paper-selector.md` 已批准的每日 cash
結果，並解除 `2026-09-29-portfolio-daily-research-review.md` 在正式 Portfolio Release
準備時遇到的盤前演練阻塞。2026-09-30 的候選 worker 完成並輸出 cash；既有
`rehearse-active-selection` 只接受 select，無法以合法空手完成零委託驗證。

發版演練可接受經嚴格核對的盤前 cash：原始提案、輸入、活動 Context 與 exact image
必須一致，部位核對為零，Selector 與接收檢查都維持 cash，無 Broker 接入、無委託、
不改正式決策。cash 不宣稱選中策略的資格或市場方向已驗證。select 分支仍須通過
原本的 deterministic Regime、策略資格與接收檢查。失敗或矛盾一律拒絕候選，
不得用此演練批准交易、改動 Risk／Broker／Execution、擴大商品／Session 或啟用 Live。

受影響鏈限候選盤前提案 → 隔離發版演練 → 去敏收據核對 → exact image／Context
準備與回滾；活動交易決策、風險硬上限、Broker 唯一出口及交易 timers 不變。
以 cash／select／不合法提案、假稱 Regime 或策略資格、非零委託、失敗回滾的目標
測試及獨立檢視驗證。正式 07:45 Portfolio 覆盤仍須在新 Release 實際啟用後觀察。
