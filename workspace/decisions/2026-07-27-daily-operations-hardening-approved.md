---
decision_id: daily-operations-hardening-approved-20260727
created_at: 2026-07-27T21:13:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: operational_reliability_and_reporting
impact_scan_status: completed
unresolved_items: 0
---

# 每日投資團隊營運強化批准

## 建議

批准在不改變投資、風控、資金或Live權限的前提下，完成四項修正：

1. 零曝險Automation狀態查詢採同一交易日兩階段升級；有曝險時仍立即告警。
2. 盤後只在全部核心證據完成後建立單一最終Run，並在最終Run後重跑Daily與Audit。
3. Report CLI以路徑、SHA-256及有效Decision狀態解析`supersedes`，不再把已正式取代的歷史Decision列為活動Pending。
4. 建立新版Session Checkpoint，明確把明日定位為第一個完整雙策略Experimental Paper週期。

## 證據

- 2026-07-27上午零曝險五分鐘監控曾重複執行，已先改為狀態驅動。
- 13:45零曝險狀態查詢暫時失敗即寄出Email，實際曝險仍為零。
- 盤後最終完成狀態曾分散於Review、Memory、Audit與多份Run。
- `price-shock-intraday-reversal-engine-development-approved-20260727`已有效取代原Pending Decision，但舊Report CLI仍列出1筆Pending。
- Session Checkpoint 004仍把已完成的盤後與夜間研究列為未完成。

## 風險與替代方案

- 零曝險告警延後只適用於零submitted委託及零開放部位；任何有曝險但Automation無法確認的情況仍立即停止新增風險並告警。
- Report CLI只接受雜湊相符、影響掃描完成且未處理項目為零的有效`supersedes`，不以實作結果或文字推測批准。
- 盤後最終Run契約只改善完成狀態，不改變策略、帳戶、風控或券商行為。
- 替代方案是維持現況，但會延續誤報、Pending誤列與導航過時風險，因此不採用。

## 批准後影響

- 更新`workflows/daily/intraday.md`與`workflows/daily/post-market.md`。
- 更新盤中狀態閘門與盤後Automation Prompt；排程、模型及推理強度不變。
- Report Tool升級至1.10.0並增加Supersedes回歸測試。
- 更新Tool Registry Automation雜湊及能力描述。
- 建立Session Checkpoint 005、交接、Run及雙重決策影響掃描。

## 決策影響掃描

- 初始掃描：`workspace/decision-impact-scans/daily-operations-hardening-20260727-initial.yaml`
- 最終掃描：`workspace/decision-impact-scans/daily-operations-hardening-20260727-final.yaml`
- 不修改：Context、Mandate、Risk Policy、Strategy State、Portfolio Policy、資金、商品、Broker與Live權限。
- Report Tool測試、Automation契約、YAML／JSON、Memory與Repository Audit均須通過。
- 第二次掃描未處理項目：0。

## 人類決定

AI Hedge Fund Manager於2026-07-27回覆「那就做吧」，批准上述四項營運修正。
