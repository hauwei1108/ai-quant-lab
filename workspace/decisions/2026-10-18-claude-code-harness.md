# Claude Code 開發 Harness

Owner 於 2026-10-18 把開發工具從 Codex 換成 Claude Code，指示「完全換成 Claude」。Owner 也指出 Codex 時代的 AGENTS.md 儀式（例如必須輸出的「Model Recommendation: SOL / xhigh / Deep」）佔滿每次對話的 context，要求「harness 需要看目前最新的趨勢使用」，並表示「我接受最一勞永逸的修法」。之後 Owner 逐項討論八個決定，結果如下。

此決定只管互動式開發 Agent 的 harness。它不改策略、商品、Session、硬風險上限、Broker 唯一出口、Paper／Live 權限或 Runtime 的模型路由；AWS 決策容器的模型由 Runtime 程式與 selector 固定（`internal/paperday/worker.go`、`workspace/automation/selector/`），不讀 `rules/active-model-routing-policy.yaml`。

## 原則

規則分三層，由下往上：

1. Runtime 程式碼負責交易安全：Risk Authorization 綁定、Broker Gateway 與 toolclient 白名單、沒有 Live 下單路徑、未知委託不重送、papercontract fail-closed、決策容器隔離與 IAM 邊界。本決定不改這一層。
2. 互動式 Agent 的確定性底線：`.claude/hooks/guard.py`（PreToolUse，出錯一律擋下）、`.claude/hooks/commit_gate.py`、`.claude/settings.json` 的 deny／ask／allow 規則，以及 CI 的 `repo-guard.yml`。必須永遠發生或永不發生的事放在這一層，不寫成文字叮嚀。
3. 文字：`CLAUDE.md` 只放推論不出來、每次都需要的事實，並受字數與禁用字測試限制。流程放 `.claude/skills/`，只在需要時載入；只跟特定檔案有關的指引放 `.claude/rules/`（必須有 `paths:`）。

新的教訓改成 hook 規則、測試、skill 或 path rule，不在 `CLAUDE.md` 增加段落。

guard 是文字比對，不是安全邊界；混淆（例如 base64、先寫腳本再執行、變數間接）仍可能繞過，最後的邊界是 Runtime 程式、IAM 與券商端的限制。2026-10-19 補上目錄追蹤、萬用字元、解壓縮目的地與 inline 程式碼的繞過後，仍留下的是執行時才組出的路徑或命令（變數、從檔案讀出的清單、程式內拼接的字串）、只在封存檔內或由伺服器決定的檔名，以及不在保護清單上、只能靠字面目錄判定的檔案；完整清單在 `.claude/hooks/guard.py` 開頭。

## Owner 決定

1. **順序：** 先在 main 落地 harness（兩個 commit：先加確定性底線，再一次切換 context），未完成的 Go Paper 重構接手時再調整重疊檔案。GitHub 的 `cloud-operations` 與 `runtime-release` environment 改成只允許 main 部署。
2. **交易金鑰：** `SHIOAJI_API_KEY`、`SHIOAJI_SECRET_KEY`、`FINMIND_TOKEN` 保留在 Owner 的 Windows 使用者環境變數，`shioaji.log` 不動。Owner 已知悉：金鑰存在時，守門 hook 的文字比對是 Agent 與券商之間的主要防線，最可能的風險是金鑰外洩到紀錄，或一張誤下的模擬單使 AWS Paper 對帳 fail closed。
3. **AWS 權限：** 互動式 Agent 只能使用開發用 profile `ai-quant-lab-codex-development`。守門 hook 擋下 `ai-quant-lab`（SSO AdministratorAccess）、`default` 與未指定 profile 的 AWS 指令。
   - Owner 先選 A，隨即以「權限開很大，因為現階段還只是 Paper」改選 B：開發用憑證放大為「預設允許、明確拒絕」，只保留 4 條底線（秘密、永久入口與提權、Live、不可回復的刪除）。AWS MCP 的執行工具也一併開放。
   - 廢除「Owner 憑證交付例外」：Agent 不從 Secret Store 或登入流程取出秘密，交付到對話或 Email。
   - 細節見 `workspace/decisions/2026-10-18-aws-access-and-infrastructure-automation.md`。
4. **電腦層級防護副本：** 不安裝。防護只存在專案的 `.claude/`。Owner 接受：Agent 以編輯工具修改 harness 檔案時只靠確認視窗把關，且已安裝的 mod 可以放行專案 hook 擋下的動作。
5. **自動記憶：** 保留 Claude Code 自動記憶，但只能放偏好與導航筆記，不能放核准。交易、Paper、Live 與執行權限只來自 Repository 內版本化的 Decision、Context 與 Release。Owner 在目前對話中親自下的指示可以確認方案，但會影響專案結果的部分必須在同一任務寫成版本化 artifact。
6. **Trial prompt：** 新增 `agent-paper-trial-premarket-1.1.0.md` 與 `agent-paper-trial-intraday-1.1.0.md`，把必要邊界直接寫進 prompt，不再要求決策容器讀取開發治理文件；1.0.0 刪除。新 prompt 在下一次 Paper Release 才生效，在那之前為 `not_observed`。
7. **獨立檢查：** 有界的 Paper 修復與一般安全路徑修改，由 `.claude/agents/safety-reviewer.md`（全新 context、唯讀、不能 commit 或部署）的檢查即算獨立檢查。完整 Operational Release、Strategy Qualification 與任何 Live 相關工作，仍需寫程式那個 session 以外的檢查：Owner 本人，或 Owner 另外啟動的獨立審查。
8. **權限模式：** 維持 Claude Code 預設的 auto 模式，部署、改變 Paper 狀態、合併 PR 與修改安全規則檔列入 settings 的 ask 規則。

## 事先約定的應變規則

- **a.** 若實測發現 hook 或 settings 的 ask 在 auto 模式下沒有交給人決定，所有會改變 Paper 狀態或正式環境的 ask 項目改為對 Agent 一律拒絕；拒絕訊息印出精確指令，由 Owner 親手執行。
- **b.** 若專案 PreToolUse hook 不在內建子 Agent 中觸發，則以 deny 規則停用內建的 general-purpose、Explore 與 Plan 子 Agent，只保留帶自身守門 hook 的專案子 Agent。
- **c.** 守門 hook 一律設定 `onFailure: block`（Claude Code 2.1.295 以上；2026-10-18 實測版本為 2.1.299）。hook 無法啟動、逾時或輸出無法解析時，工具呼叫被擋下而不是放行。

## 降低風險的動作永不延遲

取消、停損、降低部位、強制歸零、Snapshot、Reconcile 與 Kill Switch 由 guard 的 reduce-only 快速通道判定，永遠不回傳 deny 或 ask，並由 `tests/harness` 斷言。判定在解析可能失敗的步驟之前完成，且以 UTF-8 讀取輸入，避免中文理由造成誤擋。

## 刪除

`AGENTS.md`、根目錄的 `skills/`、`agents/`、`workflows/`、Model Routing Gate 與 Model Recommendation 輸出、LUNA／TERRA／SOL 與 Lean／Standard／Deep 層級名稱、各「鐵律」標題、60 秒進度規則、Checkpoint 規則、Codex Automation 與 Codex Thread 相關文字、技術棧不符或 Codex 專用的 skill，以及已無引用的 `rules/` 文字檔，都在本次變更中移除；仍有效的內容先移到唯一的新位置。歷史只保留在 Git。Risk 與 Broker 的政策資料不靠推測刪除，另開 issue 處理。

範圍外、留待另案：`tools/report` 的 `automation-config-inspect`、`automation-runtime-inspect`、`automation-control-plane-confirm`（解析本機 Codex 桌面 Automation TOML 與 Codex App Server 唯讀連線），`tools/common/automation_control_plane.py` 的 TOML reader，`tools/ops` 中引用這些收據的部分，以及對應的測試、`tools/REGISTRY.yaml` 條目與 `CLI.md` 段落。它們是 Runtime 映像內、部分綁定原始位元組的 CLI 程式與外部契約，不是開發 harness 的文字；移除屬於 Runtime 程式變更，要另提方案並隨後續 Release 處理。在那之前這些命令維持原狀，不代表 Codex 桌面排程仍是現行控制面。

同一份留待另案清單還包括：

- `workspace/templates/operational-qa-test-plan.yaml` 與 `report operational-qa-plan`／`report operational-qa` 的 schema 1（綁定 Codex 桌面 Automation 收據與已退役的 Operational QA Agent）及 schema 2（綁定已不使用的 Windows Service）。替代的 AWS Runtime QA 計畫格式落地前，需要它們的完整 Operational Release 一律 fail closed，細節見 `.claude/skills/paper-ops/references/operational-release.md`。
- `rules/active-model-routing-policy.yaml` 選定的 `rules/model-routing-policy-1.7.0.yaml`（Codex 團隊路由，含已刪除的 be_agent 角色），以及仍標為 approved 的 `workspace/decisions/2026-08-11-be-agent-luna-max-model-route.md`。該 policy 綁定 SHA，只供 `tools/report` 的 `ai-cost` 讀取，退役時要連同讀取端一起改。
- 活動 Investment Mandate 2.0.1 通知政策中的 `Codex` 回報管道與 Connector 失敗後備。Mandate 綁定 SHA，下一版再改名；在那之前的對照見 `.claude/rules/tools-cli.md`「通知」。
