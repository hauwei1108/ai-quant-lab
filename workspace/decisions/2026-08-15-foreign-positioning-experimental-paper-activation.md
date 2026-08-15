---
decision_id: foreign-positioning-experimental-paper-activation-2026-08-15
created_at: 2026-08-15T17:17:51+08:00
owner: human
status: approved_for_bounded_qualification_and_conditional_activation
decision_type: risk_profile_and_strategy_lifecycle
impact_scan_status: completed
decision_source: conversation_grill
exact_human_answer: A
affected_scope:
  - tmf-foreign-options-agreement-only 0.1.0
  - TMF day-session Paper risk stress profile
out_of_scope:
  - Paper schedules or orders
  - Live
  - deposits or risk-limit increases
---

# Foreign-positioning Experimental Paper qualification

## 決定

建立一份只供 `tmf-foreign-options-agreement-only@0.1.0` 使用的 TMF 日盤 Paper 安全規格，並以目前 main 在 AWS Development 補做完整資格檢查。只有六項 Experimental Paper 閘門全部通過，Strategy 才可從 `backtested` 升為 `experimental_paper`。

## 不降低研究標準

- 保留原本多空雙向規則，不因歷史只出現空單而刪除多單。
- 明確揭露歷史12筆交易、拿掉最大獲利後轉負及2026年集中現象。
- Paper 的目的只是以前瞻模擬資料確認集中結果能否重現，不宣稱已有穩定或統計確認的Edge。
- 不改動訊號、開盤跳空門檻、停損、成本、到期安全或13:45歸零規則。

## 安全規格

- 最多一口 TMF，每筆計畫損失上限4,000元。
- 08:46第一根一分鐘K棒完成後，先檢查跳空；最早以該棒收盤價進場，08:47起才檢查停損。
- 13:45強制歸零，禁止隔夜與週末曝險。
- 契約、資料時間、開盤觀察或停損證據不完整時保持現金。

## 有界影響檢查

- 權限與資金：只增加資格檢查能力；20萬元及既有硬上限不變。
- Risk：拒絕不可覆寫；分鐘內跳空超過計畫損失必須明列，不能掩蓋。
- Broker與Execution：本次不呼叫Broker、不發Risk Authorization、不送單。
- Automation：不新增、不啟動或修改任何排程。
- Live：禁止。
- 回復：資格失敗即保留backtested；已升級後仍可依既有規則停用，不需增加風險。
