# 2026-10-16 Paper 啟動前一次性驗證

Owner 於 2026-10-15 在目前任務要求：「在明天開始paper前再做一次驗證」。這是既有零委託診斷的延續，不批准恢復 Paper。

採用目前 Thread 的一次性 Heartbeat，2026-10-16 04:00 Asia/Taipei 啟動，在夜盤仍有新鮮行情時使用既有正式 cloud-operations 同 Runtime 驗證入口，早於 08:15 盤前流程。最晚 04:15 可開始，04:45 必須回報；遲到或未知時不補跑、不放寬行情時效。夜盤起始曆日為 2026-10-15，交易所交易日為 2026-10-16，本次隔離日盤輸入的曆日也是 2026-10-16；不得混稱為夜盤策略或真實日盤週期。

沿用已觀察成功的輸入管線與現有固定 SSM 控制面，只增加回到本 Thread 的觸發。受影響鏈為 Heartbeat → 正式 status／recovery-status → 零委託批次 → 最終退出碼／各組結果 → 安全狀態／本 Thread 回報。沒有 Source、映像、策略、Risk、Broker 交易行為或 AWS timer 變更。

影響檢查限於時間／目標 Thread／Prompt 與固定 Runtime 綁定。維持全部交易 timer 暫停與 Live 停止；綁定漂移、非零或未知委託／部位、驗證失敗均不得恢復 Paper。此排程不是新風險授權或 Paper control-plane confirmation。設定檢查及獨立檢視只證明 configuration_verified；未來觸發與整批驗證仍待實際觀察。

Owner 隨後要求全面驗證，避免問題逐日才被發現。本次獨立盤點及隔離反例確認四項安全／延續缺口，保存於 PR #88 與 Issue #82；原 Runtime 尚未修復。排程必須先核對這些反例及同一故障跨 CLI／SQLite／Host／timer／Alert／Dashboard 的必要聯合驗證，缺任一修復或證據時只能回報 blocked，不可由舊批次通過推定全面就緒。此增補只加強驗證與回報要求，不批准新增 Runtime 修復、恢復 Paper 或擴張交易權限。

契約及唯一 Prompt 見 `workspace/automation/contracts/paper-prestart-20261016.yaml` 與 `workspace/automation/prompts/paper-prestart-20261016.md`，由 `tools/REGISTRY.yaml` 綁定。完成或確定阻塞後暫停此一次性 Heartbeat；刪除這三份已完成的短期定義及其 Registry 引用和 .gitattributes 路徑規則，只留 Git 歷史，不提交執行 Evidence。
