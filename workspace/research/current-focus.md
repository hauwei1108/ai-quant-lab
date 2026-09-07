# 個人量化研究的目前主線

依 Owner 在本次工作確認的目的，研究成果以可重現結論與投入回報衡量。現有資料與研究繼續使用；不重複探索已淘汰的相同假說，不為了使用 AI 增加角色。

## 優先處理的兩條線索

1. **TMF 類股相對強弱反轉暫定候選**：`tmf-sector-relative-sideway-reversal-provisional@0.1.0` 已有 AWS Development 基準及成本壓力結果，共 33 筆，並完成暫定候選 admission。保留原規則、成本及風險，等待適用的 Sideway Low／Normal 事件；完成實際觀察前不宣稱已完成 Paper 或證明穩定優勢。資料與來源見 `cycles/research-20260901-provisional-paper-tmf-transfer/aws-development-evidence.yaml`，資格與排隊狀態仍以原 domain artifact 為準。
2. **Bear 開盤 VWAP acceptance 原凍結假說**：既有重審記錄 97 筆探索交易，6 點單邊成本後 1,069 點，8 點成本後 681 點；原 Coverage 與資料重用限制仍存在。保留為下一個有界研究方向；不以既有 TX 結果冒充 TMF 成交、帳戶或 Qualification 證據。來源見 `cycles/research-20260831-rejected-strategy-reassessment/conclusion.yaml`。沒有新的可用證據時不重跑相同績效。

## AI 比較的第一個小實驗

先比較固定策略、單一簡單篩選規則及小型模型對**相同交易機會**的取捨。只改一個選擇環節，其他進出場、成本與資金條件固定。使用已登錄的 `backtest compare-policies`；模型訓練與特徵選擇需先凍結，不能用結果反覆挑規則。

目前沒有這兩條線索的完整、凍結、逐機會 simple_rule／small_model 預測。因此目前比較效果是 **not_measurable**；已完成的 CLI 與測試只證明比較方法可執行，不證明 AI 有優勢。先取得可公平比較的資料與預測；不因 12 或 33 筆正回測就投入複雜模型，也不把少量樣本當成永遠不能探索。

盤中 AI 建議另由 Paper 新版本記錄為 advisory，實際部位依固定規則與 Runtime 安全檢查處理。部署及有效前瞻資料尚未完成時，不宣稱已取得 AI 比較結果。

## 研究與成本的停止條件

- 原規則已被既有結果淘汰：保存理由，停止相同規則的重複回測。
- 缺適用事件或配對預測：等待新證據，不降低既有資格門檻、不捏造比較數字。
- 需要與原假說不同的規則或持有時間：作為新研究，揭露既有資料使用範圍。
- 模型相對簡單規則沒有可重現改善：保留簡單規則。
- 用量只記錄 Provider 實測 tokens；AWS、資料費及人工時間只有可驗證來源才填值，未取得帳單不當成零成本，也不另建全為 null 的例行報表。

多策略動態配置、多日與日內聯合避險、更多 Agent、即時新聞情緒與大型深度學習維持延後。這份文件是研究方向與未解問題，不是策略資格或交易授權。
