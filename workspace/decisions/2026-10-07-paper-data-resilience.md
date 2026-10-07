# Paper 訊號原因與關鍵資料備援

Owner 在 2026-10-07 要求規劃並開始實作：先讓 cash 的原始原因可追查，再建立
共用 TX／TMF 行情及外資期貨／選擇權部位的可驗證備援。延續原策略名單、版本、
日夜盤範圍、Signal／Entry／Exit 規則、硬風險上限與 Simulation／Live 邊界；不購買
資料方案、不以替代策略或過期資料填補訊號、不新增盤中選策略能力。

第一段沿用 Signal Tool 已產生的不可變 artifact、既有 daily acceptance 與
append-only SQLite runtime_events，將 artifact 原始 bytes／SHA 與 accepted decision
一同保存。診斷置於 acceptance evidence，不放入具交易身分的 Decision.Signal；
缺少診斷只明示 not_observed，不更改原交易判斷。Operation Log 只投影必要摘要。

既有正式 agent-paper-timeline 新增 YYYY-MM-DD/signal 唯讀入口。新紀錄驗證 SQLite
保存的 artifact SHA；舊紀錄可比對唯一同策略、日期、Regime 且在 input 建立至
canonical acceptance 完成之間產生的檔案，但明示 legacy_identity_and_time_only，
不得冒充原決策的 Signal hash binding，也不回寫舊事件。正式 DB 欄位為 created_at。
可先發布 Host 唯讀入口讀取仍在舊 container 的 Signal；不需停止 Paper 或換 Image。

第二段沿用已實作的 FinMind、Shioaji／TAIFEX 來源、快照與來源對帳能力。新增備援須
保持來源身分真實、日期／商品／合約／Session／必要欄位一致；主來源失敗時只能用
通過相同契約的完整資料。官方最新資料 API 不代表能補任意歷史範圍。先以隔離資料
及 AWS Development 驗證等價性和故障切換，再接入正式取數；未驗證者不得標為可用。
共用資料皆失敗仍 cash，候選專用資料失敗延用 10/6 已批准的候選隔離。

本次受影響鏈：資料來源／快照 → 固定 Signal 評估 → canonical acceptance／SQLite
→ 唯讀查詢與 Operation Log；後續備援另涵蓋取數 Caller 與直接資料 reader。
Risk／Broker／委託／停損／歸零／對帳不新增權限或行為。驗證包含原始原因保存、
刪除暫存檔後仍可查、hash／身分錯誤拒絕、重送不可改寫、舊紀錄不過度認證，及
主來源失敗、備援過期／衝突／缺欄時不使用。Runtime 發布按有界修復分流，保留
發布前狀態，若需計畫性暫停則同任務恢復。未實際觀察的交易與完整週期仍明示。
