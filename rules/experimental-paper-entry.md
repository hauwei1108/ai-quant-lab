# Experimental Paper 進場規則

## 目的

Experimental Paper 是用券商模擬帳戶，在真實交易時間驗證策略、排程、資料、風控與收盤歸零會遇到什麼問題。它可以是一日實驗，也可以在明確的人類決定與每日安全終態下持續運作；它不是 Qualification，也不是 Live 前置批准。

## 唯一可阻止上 Paper 的五條安全線

首次單日或經人類明確批准的固定單一策略日常 Experimental Paper，只有下列任一項不成立時才保持暫停：

1. Live 與真實資金保持關閉。
2. 硬口數與損失上限可強制執行。
3. 停止新委託、歸零與對帳可執行。
4. 活動 Context 與其唯一策略或有界 Strategy Program 可驗證。
5. SQLite 與 Runtime log 可事後追查。

其他已知但不會突破上述安全線的缺陷、通知送達 UNKNOWN、非相關測試失敗、完整 Operational QA、跨 Session 相容性及策略 Edge 證明，不得阻止 Experimental Paper；它們可記錄後繼續。

## 最小進場檢查

- 策略的 Signal、Entry、Exit、參數、成本及樣本切分已凍結，AWS Development 基本回測沒有明顯資料錯誤；不要求先證明獲利。
- 歷史交易不足八筆、零合格事件或成本後未獲利，須如實揭露研究限制，不另作 Paper 觀察准入門檻。零事件不等於交易接線已驗證；資料缺漏造成的零事件仍是資料問題，不能以此條放行。此規則不授予正式 Qualification 或 Live 資格。
- 精確 Image、活動 Paper Context、策略版本或有界 Program、Simulation Broker、口數與損失硬上限一致。
- 受影響的核心安全測試通過。
- 同一雲端 Runtime 完成一次不送委託的控制演練，證明它能啟動、讀取 Context 並寫入 SQLite；演練不取得 Market、Portfolio、Risk、Broker、Simulation 或 Live 權限。
- 啟用前該 Release 宣告的完整 AWS timer set 必須是 disabled 且 inactive；Legacy daily Release 是既有四個 timer，Portfolio Release 是兩個 Decision timer 加一個 Portfolio tick timer。啟用失敗必須回復原 Release 的完整 timer set 或安全暫停。

不需要完整 Operational Release Preflight、Frozen QA Plan、獨立 Operational QA Decision 或三個 Canary 交易日。已批准名單內的首次候選與盤前選擇依 `rules/experimental-paper-fast-path.md`，不因沒有既往成交升級驗證。額外要求保留給 Qualification、新商品／Session／持倉能力、無界或盤中 Agent 選策略、提高硬上限、改變 Risk／Broker 行為及 Live。

## 單日實驗

- 新策略第一次 Experimental Paper 一次只批准一個正式交易日。
- AI 只在策略定義的固定時點決策；AWS Runtime 有持倉時每 60 秒檢查模擬帳戶損益與停損，不讓 AI 盤中持續重新決策。
- 單日日盤實驗依凍結計畫在收盤前執行 primary flatten，接著由獨立安全程序再次歸零與對帳；實際時點以該版本 Day Plan 為準。完成後自動停用該實驗的全部 Paper timers 並移除活動 Runtime Context。
- 任何安全失敗先停止新委託、歸零、對帳，再保持暫停；通知失敗不得阻止安全動作。
- 沒有模擬成交仍要自動暫停，且不算完成策略觀察；再次嘗試需新的單日人類指示。
- 有至少一筆模擬成交、收盤零部位及完整可追查紀錄，才算完成首次 Experimental Paper 目標。

## 日常 Experimental Paper

- 從單日改為每個交易日運作前，必須由人類明確決定固定策略、硬風險上限、每日歸零、cash 日、隔日重試及跨日暫停規則。
- 安全完成或 cash 的交易日保留未來排程；cash 日算日常流程完成，但必須標記委託與成交流程未被驗證。
- 決策排程延遲、AI／資料缺失或其他未建立曝險的當日問題，當日 fail closed，下一個交易日可以自動再跑。
- Broker、Risk、SQLite、委託、部位、取消、歸零或對帳任一安全終態不明，必須停用未來排程並建立 Recovery Gate；修復與驗證後才恢復。
- 日常運作只允許活動 Context 或 Program 明確綁定的策略版本與硬風險上限。Agent 日前選策略、多策略、夜盤或跨日能力必須有明確的人類決定與受影響範圍驗證；盤中無界切換仍禁止。

## 升級邊界

既有範圍內的有界修復依 `rules/experimental-paper-fast-path.md` 的專節分流；涉及安全路徑仍須受影響回歸與獨立檢視。以下行為變更是指實質新增或改變交易／風險能力，不以檔案位置判定，也不豁免未被證明的五條安全線。

新商品／Session／持倉能力、無界或盤中 Agent 選策略、提高硬上限、改變 Broker／Risk 行為、Qualification 或 Live，進入受影響範圍的 Operational Release 與獨立 QA。已批准、同執行能力的策略名單新增依快速通道，不以過往成交作為首次准入前提。固定單一策略在既有硬上限內改為日常 Experimental Paper，可依本規則的五條安全線、核心安全測試與同 Runtime 無委託演練進場。Live、入金及提高硬風險上限仍需人類明確批准。
