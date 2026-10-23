# Artifact 生命週期與零殘留

## 取代即刪除

- 新檔案、格式、版本、路徑、流程或實作取代舊項目時，負責這次變更的 Agent 在同一次工作中刪除被取代的檔案、引用、測試、文件與產生器。
- 不建立「之後再清」的 backlog，不保留相容副本，不讓目前工作樹同時存在兩套真相；也不為了相容舊治理而複製同類 Artifact。
- 歷史 Decision、Handoff、Scan、QA、Release 與 Evidence 只留在 Git commit。目前分支不建立 `archive/`、歷史 Evidence 鏡像或退役檔案副本；工作樹只保留仍生效或本次任務需要的檔案。

## 刪除前檢查

- 判定一般檔案是否仍有用途，至少檢查：目前引用、Runtime reader、測試、現行流程。都找不到用途就刪除，不因檔名、年代或「以後可能有用」而保留。
- Risk、Broker、Secret、Kill Switch、Live、fail-closed 與資料庫 migration 的項目不得靠機率刪除，條件以 `.claude/rules/trading-safety-code.md`「刪除與政策檔」為準。
- 研究試驗的最小紀錄（身分、家族、參數與資料指紋、結果摘要、截止時間）是選擇偏誤分析要用的正式紀錄，存在 Paper 主機 Development 環境的 append-only SQLite；清除回測明細不得讓它遺失（見 `strategy-research`）。

## 什麼可以進 Repository

- 可以：原始碼、測試、schema、migration、現行政策、現行決策，以及人工整理且仍有效的研究文件。
- 不可以：Runtime、Paper、QA 的逐次 Evidence，cache、log、本機資料庫、暫存 export、重複鏡像。`__pycache__`、`.pytest_cache`、`.ruff_cache`、coverage、build、dist 都是可丟棄的產物。
- Go Runtime 的 Agent Decision、Risk 結果、Order／Fill、Reconciliation、Review 與 Runtime Event 以 SQLite 為永久、append-only 的主資料源。錯誤只能新增更正紀錄，不得就地修改或刪除原紀錄。不為每個事件在 Repository 建鏡像檔。
- 暫存檔、一般 heartbeat、除錯 log 與非 Evidence 的中間產物不永久保存，也不提交。
- 只有明確的備份、QA 或 Qualification 批次可以匯出；匯出物只存在於工作期間，目的完成後由產生它的工作移除。

## 掃描範圍

- 一般工作只檢查並清理本次新增、產生、取代或直接影響的範圍。只有架構改版、資料目錄改造或生命週期規則改變時，才掃描整個 Repository。
- 日常開發先用 tracked diff 與明確路徑，例如 `git status --short --untracked-files=no`；不要把未追蹤的歷史 Runtime Evidence 數量當成目前的程式變更。
- `workspace/automation/`、`workspace/qa/`、`workspace/release-preflight/`、`workspace/runs/`、`workspace/risk/`、`workspace/notifications/`、`workspace/memory/` 只在本次工作直接影響它們，或進入營運發布時才展開。
- 自動檢查只攔截明確禁止的產物；不建立全檔案白名單、Artifact Registry、額外 Release Gate 或逐檔核准流程。

## 完成前

宣稱完成之前確認：被取代的項目已移除，而且窄範圍的 Repository hygiene 檢查通過（`go test ./tests/repositoryhygiene/...`；commit gate 在 commit 時也會跑）。
