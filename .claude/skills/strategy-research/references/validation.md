# 驗證

本檔是驗證判定規則的唯一位置。`strategy-validator` 子 Agent 與主 session 都照本檔執行；子 Agent 的身分、權限與輸出格式見 `.claude/agents/strategy-validator.md`。

## Validation Policy 版本

`rules/active-validation-policy.yaml` 選定 `rules/validation-policy-2.1.0.yaml`。`backtest validate` 接受 legacy Plan、`strategy-validation-policy` 2.0.0 與 2.1.0，其他版本回 `validation_policy_unsupported`（`tools/backtest/bin/backtest.py` 的 `resolve_validation_policy`）。2.1.0 只改 Experimental Paper 的前瞻計數語意，歷史 Validation 的門檻效果與 2.0.0 相同；CLI 會核對政策檔的 `historical_validation` 效果，並把政策檔路徑與 SHA-256 寫進 Validation 結果的 `validation_policy`。新的 Validation Plan 一律寫活動版本；已完成的舊 Validation Decision 不受影響。

## 輸入

- Candidate 原始定義與版本。
- Run 與完整證據。正式 Validation 只接受 Development Run（以 `backtest export` 取回並核對 SHA-256；2026-10-22 前的 AWS Development Run 是同一環境的歷史紀錄）；對本機 Run 的驗證只是探索參考。
- 事前定義的 Validation Plan，以及 `rules/active-validation-policy.yaml` 指向的活動 Policy。
- `rules/research-sample-recency.md` 與事前固定的樣本分工。
- 研究選擇前的 Memory Recall 與試驗紀錄（[trials.md](trials.md)），用來檢查先前結果接觸、家族試驗、知識截止時間與未來資訊洩漏。Recall 本身不是績效證據。

## 判定順序

1. **角色**：確認是 `return_seeking`、`regime_specialist` 或 `hedge`，且看結果後沒有更改。
2. **證據用途**：只有 `historical_validation_allowed`、且資料未被先前選擇使用時，才做歷史 Validation。`exploratory_only`、`prospective_required` 與探索損益停在研究證據或前瞻觀察，不做 Validation。Recall 顯示研究前已接觸同家族結果或後來資訊時，降級證據用途或拒絕獨立 OOS 主張。
3. **完整性**：先查資料、版本、未來資訊與禁止 Regime 曝險，任一失敗即 `rejected`。禁止或 `uncertain` Regime 的曝險必須為零，並檢查績效是否集中於單一 Regime。
4. **整體優勢**：用 `backtest validate --run <run_id> --plan <plan>`，不修改策略或 Plan 追求通過，不回頭調參。`return_seeking` 與 `regime_specialist` 看整體樣本外報酬、Sharpe 與回撤；沒有正向整體樣本外優勢即 `rejected`。不要求每個時間窗都獲利。
5. **近期證據**：近期 OOS 窗口與最後未看樣本必須符合 recency 規則。不足或已被同家族污染時，不得把舊歷史績效稱為目前可用的獨立 OOS Edge，只能降級為探索或要求前瞻證據。舊資料壓力結果與近期 Edge 分開判讀。
6. **韌性**：以正報酬窗口比例、連續失敗窗口、參數鄰域與現實成本判斷。Walk Forward、參數或成本韌性不足，但完整性與整體優勢仍成立時，輸出 `needs_revision`。Plan 標為 informational 的極端成本壓力只記錄風險，不單獨否決。
7. **Hedge**：必須證明改善 Portfolio 邊際風險。CLI 不支援時停止並記錄 Tool Gap，不得用負的獨立報酬冒充有效策略。
8. **跨 Session**：持倉跨日盤、夜盤、休市或週末的策略，另須驗證持倉跨越的每個 Session、休市跳空、流動性與成本、保證金緩衝、停損不可執行區間、持倉監控、Broker 退出能力與 Risk Stress。何時必須建立新策略版本，見 `rules/strategy-lifecycle.md`。
9. **選擇偏誤**：檢查 Trial 數與資料重用揭露（[trials.md](trials.md)）。不得為節省成本略過完整性、Regime、成本或選擇偏誤檢查。

## 結果

- 只能是 `rejected`、`needs_revision` 或 `validated_candidate`，連同全部證據保存。`backtest validate` 會寫入不可覆寫的 Validation Artifact；主 session 再依結論以 `strategy record-validation` 登錄。
- 不得以活動 Policy 追溯改寫舊 Validation Decision。舊策略只能建立獨立 Reassessment，方法限制見 recency 規則。
- 證據不足時寫 `UNKNOWN`，不推定通過。

## 驗證之後

- 歷史 Validation 通過不等於 Experimental Paper 資格。進入 Paper 依 `rules/experimental-paper-entry.md`、`rules/experimental-paper-fast-path.md` 與 `paper-ops` skill；`rejected` 或 `needs_revision` 不得進入。`provisional_paper` 准入不是 Qualification。
- Experimental Paper Qualification 另需授權資本、實際候選契約、確定性 Signal Runtime、Paper Broker 與對帳能力，由 Validation 與 Portfolio 依活動 Mandate 及全部 Tool Gate 共同建立；Validation 不得單獨批准 Paper。它在 Mandate 下由 Agent 自主建立（`rules/strategy-lifecycle.md`），不是正式 Strategy Qualification，不需要寫程式那個 session 以外的檢查。
- 正式 Strategy Qualification（`paper-ops` 分流表中需要完整 Operational Release 的那一列）的獨立證據檢查由 `strategy-validator` 子 Agent 執行，對照見 `paper-ops`；依 Owner 2026-10-19 決定（`workspace/decisions/2026-10-19-lighter-harness.md`），寫程式那個 session 以外的檢查只用於 Live 相關判斷與 Go Paper 首次接手。`strategy-validator` 的結論不單獨構成正式 Strategy Qualification。
- Validation 不決定資金或委託。Live Evidence Sufficiency 與就緒判定由 Owner 以 `/live-readiness` 執行；Validation 只能共同提出 `recommend_first_live` 建議，不得批准或啟用 Live、入金或提高絕對風險上限。
