# Paper Dashboard 首頁改成 FreqUI 版面

本決定細化 `workspace/decisions/2026-10-20-dashboard-freqtrade-redesign.md`。那份文件與 `workspace/decisions/2026-08-28-readonly-web-dashboard.md` 的 Human Decision 都繼續有效，本文件只改變首頁的排列方式。

## 背景

Phase 1b 發布後，Owner 看了正式環境說「感覺不像 FreqUI」。比對 FreqUI 官方截圖與我們的畫面後，差距主要在版面結構：

- FreqUI：左邊一條整頁高的總覽欄，右邊一張大價格圖，下面接持倉與交易表。
- 我們：首頁仍是由上往下的長報告，12 個全寬區塊，約 4 個螢幕高，價格圖排在第 8 塊。

## Owner 決定（2026-10-20，Claude Code session）

1. **首頁改成左右結構**（Owner 選「改成左右結構」）：
   - 左 3 欄是總覽：最上面依序是今日狀態、部位、今日損益、系統，也就是 FreqUI 放控制按鈕的位置；下面分頁收納決策、交易階段、績效、交易日、風險、覆盤。
   - 右 9 欄依序是大價格圖、目前部位、交易明細、最近交易。
   - 2026-08-28 決定 5 要求「首頁優先顯示今日狀態、目前部位、今日損益與系統摘要」，以左欄最上方滿足；Decision、Stage Timeline、Performance 收在左欄的預設分頁內，Recent Trades 在右欄。
2. **長說明收進 ⓘ**（Owner 選「收進 ⓘ」）：
   - 每格保留一行白話結論。
   - `UNKNOWN`、「—」與一行證據狀態永遠顯示。
   - 較長的解釋要點 ⓘ 才展開，手機也點得開。
3. **價格圖先用現有資料**：只用現有的 60 秒價格線；空手日不畫假線，只寫明沒有價格紀錄。日 K 線是否從 Phase 3 提前，待量出空手日比例後再問 Owner。

## 不變的部分

- 只看不操作（GET-only），沒有控制按鈕。
- 固定格線，不能拖曳。
- 紅賺綠賠、正負號。
- 永遠標示 PAPER · SIMULATION。
- CSP 不變。
- 缺資料一律顯示 `UNKNOWN` 或「—」，不得顯示成 0、空手或平線。
