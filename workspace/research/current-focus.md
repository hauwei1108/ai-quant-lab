# 個人量化研究的目前主線

依 Owner 在本次工作確認的目的，研究成果以可重現結論與投入回報衡量。現有資料與研究繼續使用；不重複探索已淘汰的相同假說，不為了使用 AI 增加角色。

## 目前主線：補 Bull／Bear 行情會出手的 TMF 日盤策略

Paper 名單的三個策略（類股相對強弱、公股銀行護盤、借券費率）都只在 Sideway 出手（issue #164）。
研究批次 1 的方案是 `workspace/plans/2026-10-30-bull-bear-day-strategy-research.md`，Context
`workspace/context/bull-bear-day-strategy-research-20261030.yaml`，結果寫在
`cycles/research-20261030-bull-bear-day-candidates/`。候選與事前判定見方案 §3：

1. **Bull**：`tmf-prior-day-volume-confirmed-return-long-only@0.1.0` 用完整 TMF 歷史重跑同一凍結規則（原本只有 2 筆）。
2. **Bear**：Bear 早盤 VWAP acceptance 的 TMF 轉移（0916 已凍結 config），先釐清舊「淘汰」是資料缺漏還是績效；分鐘棒拿不到就記 Tool Gap。
3. 第二批次：四碼廣度、TXO 等 `coverage_insufficient` 的 Bear continuation，補 2025-08 之後資料重算 Coverage。

`tmf-sector-relative-sideway-reversal-provisional@0.1.2` 已在 Paper 名單，等待實際觀察；不宣稱已證明穩定優勢。
2026-10-29 起 Paper 由每個策略自己判斷多／空／不做，AI 選擇器與 Codex 已退役
（`workspace/decisions/2026-10-29-retire-single-day-trial-and-codex.md`），原「AI 比較的第一個小實驗」不再是主線；
`backtest compare-policies` 仍可用，但沒有新的比較題目。

## 研究與成本的停止條件

- 原規則已被既有結果淘汰：保存理由，停止相同規則的重複回測。
- 缺適用事件或配對預測：等待新證據，不降低既有資格門檻、不捏造比較數字。
- 需要與原假說不同的規則或持有時間：作為新研究，揭露既有資料使用範圍。
- 模型相對簡單規則沒有可重現改善：保留簡單規則。
- 用量只記錄 Provider 實測 tokens；AWS、資料費及人工時間只有可驗證來源才填值，未取得帳單不當成零成本，也不另建全為 null 的例行報表。

多策略動態配置、多日與日內聯合避險、更多 Agent、即時新聞情緒與大型深度學習維持延後。這份文件是研究方向與未解問題，不是策略資格或交易授權。
