# 營運 Release Freeze 規則

## 目的

確保一次可能產生交易副作用的營運週期，使用同一組已驗證的 executable與安全設定。Release Freeze不是文件封存系統。

本規則用於 Qualification、未單獨完成 Paper 的策略、增加商品／Session、無界或盤中 Agent 選策略、提高硬上限、Risk／Broker／Execution 行為變更與 Live。首次單日、固定單一策略日常 Experimental Paper，或 `rules/experimental-paper-fast-path.md` 定義的有界 Paper 策略名單，固定相同必要 Binding，但不要求 Frozen QA Plan 或獨立 QA Decision，也不取得 `operational_ready`。

## 狀態

固定 Paper 的有界修復依 `rules/experimental-paper-fast-path.md` 專節完成受影響安全驗證與獨立檢視，使用新的 exact-image Release／Context 與原輕量 Entry；不回填舊 Frozen Release，也不取得 `operational_ready`。

`draft → frozen → canary → operational_ready → retired`

- `draft`：可修改，不取得營運權限。
- `frozen`：必要執行Binding固定，可做正式QA。
- `canary`：適用QA通過，可在已批准風險內累積Runtime Evidence。
- `operational_ready`：同一Release取得足以支持營運結論的Runtime Evidence；不授予Live。
- `retired`：不得開新 Cycle；目前工作樹移除其 Manifest 與 Evidence，歷史由 Git 或明確外部備份保存。

## 必要 Binding

只固定會影響交易副作用的項目：

- executable或精確Source版本。
- Runtime與部署設定、執行身分。
- Task Context、Strategy／Protocol。
- Risk Policy、Broker Policy與必要市場資料契約。
- Automation／Scheduler Definition（若適用）。
- 該Release的QA Plan與QA Decision。

AGENTS、一般治理文件、研究報告、Audit lifecycle、Tool Gap resolution、成本Observation、Handoff與Parent Report不得成為Release必要Binding，除非它們本身就是Runtime直接讀取的設定。

## 變更與放行

- Frozen以上的必要Binding改變時建立新draft，不原地修改歷史Release。
- 不影響必要Binding的文件或治理文字變更，不使Release失效。
- QA依Release實際Exposure Scope執行，不要求無關Session。
- Canary需要多少週期由事前QA Plan依風險、故障模式與樣本目的決定；不得使用未經分析的固定數字。
- 只有獨立QA可以建議進入Canary或`operational_ready`；Live仍需人類批准。

取消、停損、降低部位、強制歸零或停止新風險可立即執行，且不得等待Release文件更新。
