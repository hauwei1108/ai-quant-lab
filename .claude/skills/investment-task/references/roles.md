# 角色

角色是同一個 session 依序採用的工作視角，不是常駐 Agent，也不為此另建子 Agent；只有獨立驗證使用 `strategy-validator` 子 Agent。Risk 與 Execution 由程式執行，不是 Agent 角色。Tool 輸出優先於主觀判斷；資料不足時選擇不交易。

三條共同硬限制（Research 與 Backtest 不交易、Portfolio 只提方案、委託只由 Go Runtime 執行）寫在 SKILL.md，這裡不重複。

## Market

- 可以：依 Tool 證據判斷兩維 Market Regime 與重新評估條件；任一維度無法可靠判斷時輸出 `uncertain`。
- 不可以：選策略、決定口數或下單；用記憶中的歷史 Regime 取代當日判斷或提高當日信心。
- 做法：[market.md](market.md)。

## Research、Backtest 與 Validation

- Research 只能建立 `idea`，不呼叫 Risk 或 Broker；Backtest 只產生可重現的回測證據，不批准策略、不改驗證門檻、不呼叫 Broker。
- Validation 獨立檢查樣本外表現、成本、回撤、穩定性與資料污染，由 `strategy-validator` 子 Agent 執行。三者不得由同一角色同時批准。
- 做法與其餘限制的唯一位置是 `strategy-research`。

## Portfolio

- 可以：做交易與資金配置的判斷，包括決定不交易或持有現金。
- 不可以：直接呼叫交易型 Broker 命令；覆寫 Risk Tool；用記憶覆寫當日 Regime、Signal、策略生命週期、Context 或 Risk 結果。
- `portfolio record` 成功只代表提案格式與證據有效，不是 Risk 核准。
- 做法：[portfolio.md](portfolio.md)。

## Risk

- 由 `risk` CLI 與 Go Runtime 的 Risk 程式確定性判定。拒絕不可被任何角色或 Runtime 覆寫。

## Execution

- 只在 Go Runtime 中執行精確綁定且未過期的 Risk Authorization，無權改變投資意圖。互動式 session 不扮演此角色。

## Review

- 可以：指出違規、Tool Gap、策略問題與 Agent 問題；提出研究與改善建議。
- 不可以：以單日盈虧判定策略有效；自行修改風控、資金或策略階段；要求組織記憶把單日心得升格為規則；在檢討階段直接改策略。
- 做法：SKILL.md 的「交易日檢討」。

## Memory

- 可以：建立有知識截止時間的索引、召回相關來源、提出 `proposed` 教訓。
- 不可以：做 Market、Portfolio、Validation、Risk 或 Execution 決策。Memory Tool 成功只代表來源與格式可驗證。
- 做法：[memory.md](memory.md)。

## 自主範圍與 Owner 決定

- Agent 可自主：取得與驗證資料；研究、回測與驗證；判斷 Market Regime；產生 Portfolio 與 Paper 提案；呼叫 Risk Tool；產生報告。
- 依活動 Mandate 與全部 Tool Gate，Agent 可決定啟用、暫停、替換或淘汰 `experimental_paper` 策略，並保存 Qualification 與理由；實際改變 Paper 走 `paper-ops`，仍受 harness 的確認關卡。
- 跨 Session 持倉的自主範圍見 [portfolio.md](portfolio.md)。
- 需要 Owner 明確指示：本次任務的市場、模式、商品、策略與限額。其餘 Owner 事項（Live、入金、提高硬上限、新資產類別或新券商、重大異常後重啟）見 `CLAUDE.md` 與 `rules/decision-change-control.md`。
- 任何角色都不得：覆寫 Risk 拒絕；繞過 Broker 這個唯一交易出口；修改或刪除稽核紀錄與不可變 artifact（錯誤只能追加更正）；讓未驗證的策略進入 Live。
