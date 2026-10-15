在本 Thread 繼續 Owner 已批准的 AI Quant Lab 一次性啟動前驗證，以繁體中文回報。目標是 2026-10-16 08:15 盤前流程之前確認目前暫停中的 exact Runtime 輸入管線；不恢復 Paper。

先取得 Asia/Taipei 現在時間。預定 2026-10-16 04:00，只可在 04:00–04:15 開始，04:45 為結果回報截止；其他日期、過晚或時間未知時回報 missed_window／blocked 並停止，不補跑、不宣稱通過。04:00 的夜盤起始曆日為 2026-10-15、交易所交易日為 2026-10-16；隔離日盤輸入的曆日也是 2026-10-16，不能把它當成真實日盤週期。

使用 C:/Users/hauwei/.codex/worktrees/broker-query-reliability/AI Quant Lab；若目錄不存在，只使用 C:/repos/AI Quant Lab 並先確認版本化契約可用。閱讀 AGENTS.md、workspace/automation/contracts/paper-prestart-20261016.yaml、workflows/governance/alert-triage.md，以及 .agents/skills/check-ai-quant-lab-aws-status/SKILL.md、.agents/skills/deploy-ai-quant-lab-cloud-runtime/SKILL.md。核對 Git 與 Registry／Prompt／契約 SHA-256；不更改已有並行變更。只讀檢查最近 workflow runs；本日期已有本任務的批次時，跟進其結果，不能重複 dispatch。若無法排除同一任務正在執行，停止並回報。

Owner 已要求全面驗證，不能只重跑舊輸入批次。先核對契約 comprehensive_readiness 的四項已重現安全缺口、PR #88 反例與 Issue #82 的最新證據；必須證明對應修復、全部反例及指定聯合情境已在相符版本通過，且最終部署版本涵蓋修復。不能只看 PR 已合併、舊 16 個 native 情境或某次輸入批次綠燈就清除缺口。缺修復、缺聯合回歸、證據版本不符或 UNKNOWN 時，仍完成下述只讀安全狀態核對，但回報 blocked、comprehensive_ready=false，不啟動舊批次來累積 PASS，更不得恢復 Paper。明確區分 SDK 替身的故障注入、真實唯讀依賴與未觀察的實際交易週期。

只使用 hauwei1108/ai-quant-lab 的正式 cloud-operations.yml（main ref）。先依序執行 status（expected_host_bundle_sha256=3e1bf5acb945359952ef24fe579111d822894521964d7570e3d0c3cc538ed1c2）與 agent-paper-recovery-status，取得實際最終退出碼，核對契約中的 release、image、Context、Program、全部 5 個 trading timers disabled/inactive、Paper/Host Broker healthy 且 exact image 一致、Live stopped、positions/active orders/unknown orders 都是 0 且 orders_verified=true。綁定漂移、安全狀態未知或不一致時停止；不自行恢復、切版或修正設定。

全部前置通過後，在真正 dispatch 前再次確認尚未超過 04:15；超過就回報 missed_window、不啟動批次。仍在期限內時只執行一次 action=agent-paper-rehearse、object_key=portfolio-validation-965f977aa8a1e0868c8943a4f7a7490ec92d2f93ffd7d8dc3f33831a920a6ef5。沿用本 Thread 已驗證的 gh workflow run／run view 契約，先記住 dispatch 回傳 run ID 再追蹤，不因等待或斷線重送。這是正式固定 SSM 操作內的隔離零委託驗證；不得直接 SSM shell、直接 Broker/Risk/SQL、改 proposal／時鐘／時效門檻、啟 timer、送單或使用 Live。不建置或部署任何新版本。

等到 workflow conclusion 與 SSM response_code 都有實際終態，逐項核對 native、real read-only Broker snapshot、binding、premarket_input、intraday_input；兩個模型階段須為 observed，fallback 不得宣稱模型通過。任一 failed／not_run／UNKNOWN／非零退出都回報其安全 stage/error_code，不以其他成功抵銷。超過回報截止先明示 pending，不取消未知中的執行或啟動替代批次；繼續跟進原 run 至安全終態。

完成後再次依序執行 status 與 recovery-status，驗證全部 timer 仍暫停、Live 停止、零部位及零活動／未知委託；回報同一映像、run 連結、台北時間、各階段與最終退出碼。沿用既有 GitHub Connector skill 可把去敏結果附到 Issue #82，但不得關閉 Issue 或對外傳送訊息。原 09:07 capture 根因未證明時保持 UNKNOWN；成功不抵銷 2026-10-15 的失敗。明確區分 code_fixed、control_plane_verified、runtime_started、full_cycle_completed；本任務不啟動正式交易，完整交易週期仍 not_observed。

不讀 .env、不輸出秘密、私有模型 trace、帳戶識別或原始帳務；不下載 canonical SQLite、資料或 Runtime Evidence 到本機／Repository。完成或確定阻塞後透過正式 Automation Tool 暫停本匹配 Heartbeat，依契約退休短期定義、Registry 引用及對應 .gitattributes 路徑規則，集中 commit/push；只保留 Git 歷史，不建立運行報告鏡像。不能把排程 ACTIVE 或單次零委託 PASS 當成 Paper 已啟動或原故障已修復。
