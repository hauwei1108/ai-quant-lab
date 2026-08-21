# Experimental Paper 進場規則

## 目的

Experimental Paper 是用券商模擬帳戶，在真實交易時間驗證策略、排程、資料、風控與收盤歸零會遇到什麼問題。它可以是一日實驗，也可以在明確的人類決定與每日安全終態下持續運作；它不是 Qualification，也不是 Live 前置批准。

## 唯一可阻止上 Paper 的五條安全線

首次單日或經人類明確批准的固定單一策略日常 Experimental Paper，只有下列任一項不成立時才保持暫停：

1. Live 與真實資金保持關閉。
2. 硬口數與損失上限可強制執行。
3. 停止新委託、歸零與對帳可執行。
4. 活動 Context 與唯一策略可驗證。
5. SQLite 與 Runtime log 可事後追查。

其他已知但不會突破上述安全線的缺陷、通知送達 UNKNOWN、非相關測試失敗、完整 Operational QA、跨 Session 相容性及策略 Edge 證明，不得阻止 Experimental Paper；它們可記錄後繼續。

## 最小進場檢查

- 策略的 Signal、Entry、Exit、參數、成本及樣本切分已凍結，AWS Development 基本回測沒有明顯資料錯誤；不要求先證明獲利。
- 精確 Image、活動 Paper Context、唯一策略版本、Simulation Broker、口數與損失硬上限一致。
- 受影響的核心安全測試通過。
- 同一雲端 Runtime 完成一次不送委託的控制演練，證明它能啟動、讀取 Context 並寫入 SQLite；演練不取得 Market、Portfolio、Risk、Broker、Simulation 或 Live 權限。
- 啟用前四個 AWS timer 必須是 disabled 且 inactive；啟用失敗必須回復安全暫停。

不需要完整 Operational Release Preflight、Frozen QA Plan、獨立 Operational QA Decision 或三個 Canary 交易日。這些嚴格要求保留給 Qualification、增加策略／商品／Session、讓 Agent 選策略、提高硬上限、改變 Risk／Broker 行為及 Live。

## 固定策略日常 Paper 快速通道

人類已明確批准固定單一策略、既有商品與 Session、既有 Broker／Risk 行為及既有硬風險上限時，開發或調整只走下列最短流程：

1. 比對活動 Context 與本次 diff，確認沒有增加策略、商品、Session、交易權限、口數、損失上限或改變 Broker／Risk 行為。
2. 只執行受影響功能的目標測試與五條安全線所需的核心安全測試；非相關測試、未使用的 Session 能力與策略獲利證明不列為放行條件。
3. 只有交易 Runtime Source 或其依賴改變時才重建並發布精確 Image；只改 GitHub Workflow、Prompt 或不進入交易 Runtime 的控制面時，不得要求重建相同 Runtime。
4. 對最終候選執行一次同 Runtime、零委託控制演練。盤前與盤中屬同一候選時必須共用完全相同的活動 Context；不得因重新產生等價 Context 而製造不必要的雜湊漂移與重跑。
5. 啟用後只確認正式排程已啟用、Simulation 與 Live 關閉狀態正確、Runtime／SQLite 可追查。達成後即進入日常 Paper，不再追加 Frozen QA Plan、獨立 QA 或額外 Canary 天數。

候選修正若改變交易 Runtime Source、活動 Context、策略版本或任一安全線，才重跑直接受影響的建置、測試或演練；其他修正不得把整套流程從頭再跑。日常 Paper 中不突破安全線的資料品質、通知、觀察性或策略表現問題，保留 Log 並在後續開發處理，不得事後撤銷已成立的 Paper 放行。

只有五條安全線任一不成立，或變更跨越本規則的升級邊界，才必須保持暫停。Agent 不得因完整流程比較熟悉、較容易產生 Evidence，或旁支問題看起來重要，就自行改走完整 Operational Release。

## 單日實驗

- 新策略第一次 Experimental Paper 一次只批准一個正式交易日。
- AI 只在策略定義的固定時點決策；AWS Runtime 有持倉時每 60 秒檢查模擬帳戶損益與停損，不讓 AI 盤中持續重新決策。
- 正常日於 13:45 平倉，13:46 由獨立安全程序再次歸零與對帳，然後自動停用全部 Paper timers 並移除活動 Runtime Context。
- 任何安全失敗先停止新委託、歸零、對帳，再保持暫停；通知失敗不得阻止安全動作。
- 沒有模擬成交仍要自動暫停，且不算完成策略觀察；再次嘗試需新的單日人類指示。
- 有至少一筆模擬成交、收盤零部位及完整可追查紀錄，才算完成首次 Experimental Paper 目標。

## 日常 Experimental Paper

- 從單日改為每個交易日運作前，必須由人類明確決定固定策略、硬風險上限、每日歸零、cash 日、隔日重試及跨日暫停規則。
- 安全完成或 cash 的交易日保留未來排程；cash 日算日常流程完成，但必須標記委託與成交流程未被驗證。
- GitHub 延遲、資料缺失或其他未建立曝險的當日問題，當日 fail closed，下一個交易日可以自動再跑。
- Broker、Risk、SQLite、委託、部位、取消、歸零或對帳任一安全終態不明，必須停用未來排程並建立 Recovery Gate；修復與驗證後才恢復。
- 日常運作仍只允許活動 Context 綁定的唯一策略與硬風險上限。Agent 日前選策略、多策略或盤中切換必須另案批准與驗證。

## 升級邊界

增加策略／商品／Session、讓 Agent 選策略、提高硬上限、改變 Broker／Risk 行為、Qualification 或 Live，重新進入完整 Operational Release 與獨立 QA。固定單一策略在既有硬上限內改為日常 Experimental Paper，可依本規則的五條安全線、核心安全測試與同 Runtime 無委託演練進場。Live、入金及提高硬風險上限仍需人類明確批准。
