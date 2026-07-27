---
decision_id: staged-paper-entry-proposal-2026-07-25
created_at: 2026-07-25T08:50:00+08:00
owner: AI Hedge Fund Manager
status: superseded
decision_type: strategy_lifecycle_governance
---

# 分級前瞻證據與受限Paper試驗提案

## 問題

把252個新完整交易日全部放在Paper之前，約需一個交易年度，會延後取得實際訊號、Portfolio、Risk、Broker、對帳與通知流程的前瞻營運證據。Paper沒有真實資金風險，本來就應是驗證這些工作的階段。

## 建議制度

### 第一層：受限Paper試驗資格

凍結規則後至少累積：

- 20個新完整交易日。
- 至少2筆新完整往返；交易不足則繼續等待，不強迫下單。
- 未發生未來資訊、Runtime／Config雜湊改變、禁止Regime曝險、到期不安全、缺價替代或證據不一致。
- 日內策略的隔夜曝險與日盤收盤未平部位均為零。
- 基準與現實成本情境沒有觸發事前失敗條件。
- 以20萬元、實際商品點值、保證金、成本及Risk Policy 1.2重新通過帳戶壓力測試。
- Email異常通知已實際連接並完成測試。
- 由人類明確批准進入受限Paper。

受限Paper限制：

- 一次只啟用一個策略。
- 最多一口TMF，Paper資本20萬元。
- Risk Tool拒絕不可覆寫，Kill Switch維持可用。
- 不得升級Live，也不得把短期Paper盈虧用來調參。

### 第二層：完整Paper完成條件

維持既有授權：

- 至少6個日曆月。
- 至少20筆完整往返。
- 兩者都必須達成；不得為湊筆數強迫交易。
- 同時驗證成交偏差、停損、對帳、通知、Agent決策品質與風險狀態機。

### 第三層：實盤考慮資格

- 累積至少252個凍結後新完整交易日。
- 至少20筆新完整往返。
- Shadow與Paper期間的全部證據可連續稽核，策略、Runtime與門檻沒有結果導向修改。
- 完整Paper條件、Validation、Risk與人類Live／入金批准全部通過。

## 影響

252日不取消，而是從「Paper前等待」移到「Live前確認」。這能較早測試Agent投資團隊的完整工作流，同時不拿真實資金交換統計確定性。

## 尚待批准

本提案已由`agent-autonomy-mandate-2.0-2026-07-25`取代。人類選擇不設固定Paper前等待天數，也不設固定Live月份或交易筆數；改由Agent依Tool證據判斷充分性。

