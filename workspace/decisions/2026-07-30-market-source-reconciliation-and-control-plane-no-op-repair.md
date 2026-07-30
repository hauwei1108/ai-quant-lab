---
decision_id: market-source-reconciliation-and-control-plane-no-op-repair-20260730
created_at: 2026-07-30T20:04:00+08:00
analysis_as_of: 2026-07-30T19:46:36.9958287+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: platform_operational_data_and_automation_semantics
impact_scan_status: completed
unresolved_items: 0
scope:
  path: workspace/governance/operating-scope/ai-quant-lab-tmf-paper-1.4.0.yaml
  sha256: 6fe74a94c0f5e54cfb277b1c1a4cd84ddf5db38505d664764a0ac5c085d283bb
---

# 市場來源對帳與控制面無狀態轉移修復

## 人類批准與事件

基金經理人於2026-07-30指出日盤盤後排程有需要修復的問題，且19:20收到異常信。
經Gmail回執與Repository不可變證據核對，該信為
`alert-4b313318f7c050f558fe`，寄送時間為2026-07-30T19:20:49+08:00。

日盤盤後主排程已於18:47:48啟動，18:51完成零委託、零部位及`flat_reconciled`交易安全終態；
問題不是漏跑，而是下列兩項治理語意過嚴：

1. Shioaji完整一分鐘K棒與FinMind／交易所日彙總的OHLC完全一致，但成交量統計口徑不保證
   相同；舊CLI把任何成交量差異等同價格或契約錯誤，誤升級為重大異常並停止未來新風險。
2. 日盤曝險監控本來已由雜湊驗證為`PAUSED`，不需要狀態轉移；舊Workflow仍要求目前
   Automation子Run必須取得正式Handler，因而把安全的無動作狀態誤列為治理異常。

## 核准修正

- `trade_date`、`session`、`product`、`delivery_month`、OHLC及資料完整性為決策關鍵欄位，
  必須完全一致；缺值或不一致仍停止未來新增風險並建立重大異常。
- `volume`是跨來源診斷欄位。差異必須保存絕對值及比例，但在決策關鍵欄位全部相符時，
  單獨的成交量差異只建立警告Observation，不停止新風險、不寄重大異常信。
- 不使用任意百分比容忍值掩蓋差異，也不回寫既有交易、安全Terminal、Alert或對帳Artifact。
- Automation確實需要`ACTIVE／PAUSED`狀態轉移時，正式Tool確認仍是硬性閘門；
  若設定已由雜湊驗證為目標狀態且不需轉移，只記錄
  `configuration_verified_state_transition_not_required`。這不代表Scheduler Runtime已驗證。
- Handler在「需要狀態轉移」時不可用仍然fail-closed；本修正不提高Paper或Live權限。

## 不變邊界

- 20萬元、最多一口、既有Risk上限、策略、排程時間與模型不變。
- Live維持關閉；不得登入正式帳務、啟用CA或送正式委託。
- 日盤、夜盤與跨午夜皆為required。
- 今日原Alert依舊是舊規則當下的真實紀錄，不刪除、不覆寫；修正後以新不可變對帳Artifact
  重新分類並建立Incident Resolution。

## 生效條件

- Market CLI、CLI文件、Registry、Risk Gate、日夜盤Workflow、夜盤Context、
  Automation Prompt與雜湊完成同步。
- 價格不一致、成交量單獨不一致、缺契約、無狀態轉移及必要狀態轉移Handler失敗皆有測試。
- 保留的2026-07-30來源資料經新版CLI重跑，得到可驗證的新對帳Artifact。
- Operational Preflight、Report Audit、Decision Impact固定點、Git commit及push全部完成。

## 決策影響掃描

- 初次掃描：
  `workspace/decision-impact-scans/market-source-reconciliation-control-plane-no-op-20260730-initial.yaml`
- 最終固定點重掃：
  `workspace/decision-impact-scans/market-source-reconciliation-control-plane-no-op-20260730-final.yaml`

## 生效結果

- Market CLI已將決策關鍵欄位與成交量診斷欄位分離；價格／身分／完整性不符仍fail-closed。
- 2026-07-30保留證據重跑為`matched_with_noncritical_volume_difference`，兩個月份OHLC完全一致，
  成交量差異完整保留，`future_new_risk_effect=none_from_this_check`。
- Report CLI只允許零曝險且雜湊驗證為`PAUSED`的無轉移分類；`ACTIVE`無動作宣稱會被拒絕。
- 日盤盤後與七個夜盤Automation已透過正式Automation Tool同步；排程、模型、通知與權限未變。
- 既有19:20 Alert、Incident、交易安全Terminal及舊對帳Artifact全部保留；另建Resolution說明
  舊規則誤判，不改寫歷史。
- 本次變更重置營運Canary；離線發佈通過不代表Scheduler Runtime、策略Edge或Live資格通過。
