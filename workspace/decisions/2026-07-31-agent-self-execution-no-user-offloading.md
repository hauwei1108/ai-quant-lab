# Agent 自行執行與禁止轉嫁使用者決策

- `decision_id`: `agent-self-execution-no-user-offloading-20260731`
- `decided_at`: `2026-07-31T19:59:03.7740080+08:00`
- `decided_by`: `AI Hedge Fund Manager`
- `status`: `approved_pending_propagation`
- `impact_scan_status`: `blocked`
- `risk_or_authority_change`: `false`

## 決定

使用者交付給 Agent 的工作，只要在已授權範圍內，且 Agent 可透過現有 Tool、CLI、App、Connector、
正式控制面、Browser 或本機能力安全完成，就必須由 Agent 自行執行，不得要求使用者代為操作。

Agent 在請求使用者採取行動前，必須先用盡可發現的安全能力與既有授權，並以可驗證證據確認阻塞。
不熟悉入口、介面使用錯誤、節省時間、方便或希望使用者照教學操作，都不是合法的轉交理由。

## 人類專屬例外

只有下列本質上需要人類的事項才可請使用者處理：

- 授予、擴張或撤銷 Agent 尚未取得的權限。
- 在會實質改變範圍、風險、資金、Session、Paper／Live 或完成標準的方案間作選擇。
- 提供 Agent 無法存取的外部證據，或完成秘密、憑證與本人帳戶操作。
- 法律、財務、合約、付款、入金或其他必須由本人完成的實體世界行動。

請求上述人類行動時，Agent 必須先列明已完成內容、精確阻塞與唯一必要下一步。

## 不變安全邊界

本決定只規範工作責任歸屬，不授予任何新增投資、Risk、Broker、Paper、Live、通知、Release 或
Operational QA 權限。Risk Tool 拒絕、Broker 唯一出口、Live 人類批准、秘密禁令、Frozen Release
與所有 fail-closed Gate 均不受影響。

## 影響掃描

- 第一次掃描：
  `workspace/decision-impact-scans/agent-self-execution-no-user-offloading-20260731-initial.yaml`
- 同步後重掃：
  `workspace/decision-impact-scans/agent-self-execution-no-user-offloading-20260731-post-sync.yaml`
- 目前阻擋：安全的 release-scoped Audit 與 Issue #7 版本控制分類邊界尚未完成。
- 最終要求仍為 `unresolved_items: 0`；未達成前不得宣稱治理同步已完整 commit／push 生效。
