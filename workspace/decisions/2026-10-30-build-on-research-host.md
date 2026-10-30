---
decision_schema_version: 1
decision_id: build-on-research-host-20261030
date: 2026-10-30
owner: Repository Owner
status: approved_for_research_host_builds
decision_source: On 2026-10-30 the Owner said in the project thread that the weekday build window "拖慢我們的開發進度" and asked to remove it (09:43 Taipei), picked "建置移到研究機" on the coordinator's decision card, and picked "核准，照方案做" on the decision card for workspace/plans/2026-10-30-build-on-research-host.md (09:54 Taipei).
supersedes_in_part: agent-host-deploy-20261029
authority_effect: no_change_to_paper_or_live_authority
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# Paper 主機的映像與控制包改在研究機建置

## Owner 決定（2026-10-30）

1. `workspace/decisions/2026-10-29-agent-host-deploy.md` 第 1 項的 `build-release` 換成 `import-release`；第 2 項的建置規則改為：建置在共用研究機以 `build-paper` 進行，只建 `origin/main` 上的 commit；Paper 主機只匯入包含上一次匯入 commit 的 commit。**平日 06:00–14:29 不能建置的時間窗取消**，匯入也沒有時間窗。
2. 研究機 Document `ai-quant-lab-research` 加 `build-paper`（`workspace/decisions/2026-10-30-research-host.md` 第 3 項的動作清單擴大）。
3. 映像與控制包經專案 bucket `transfers/paper/builds/<commit12>/` 的固定 key 與 Agent 產生的短效預簽網址傳送；Paper 主機核對兩個 sha256、映像檔 OCI index 指向的唯一 manifest（tag、設定檔 digest = 研究機的 image ID）、載入後的 tag、本機 image ID = 該 manifest digest、各層 `diff_ids` 與 `linux/arm64`，不符就拒絕；之後換版用 Paper 主機自己的 image ID。
4. 不變：安裝控制包與換版時 Paper 必須空手；`install-control`、`upgrade-paired` 與換版類指令只執行 Owner 在對話中核准的那一次；IAM 邊界、bucket policy、主機角色不變；研究機不放秘密、不碰 Paper 主機。

## 已知風險（Owner 已知悉並接受）

- 信任範圍變大：Paper 主機改跑研究機建的映像，研究機與 crypto-quant-lab 共用 root。研究機被入侵就能換掉 Paper 的映像（映像在 Paper 主機上會拿到券商秘密）；sha256 只保證傳輸完整，不保證研究機誠實。
- 研究機以 `--privileged` 執行釘住 digest 的 `tonistiigi/binfmt` 映像重新註冊 arm64 模擬。
- QEMU 下建置時間第一次實機前 `UNKNOWN`（2026-10-30 有快取約 10 分鐘）。
- 2026-10-30 實機：Paper 主機 Docker 29 用 containerd 映像儲存，image ID 是 manifest digest，和研究機的設定檔 digest 不同，第一次匯入以 `image_id_mismatch` 拒絕。改為上面第 3 項的核對（PR 修訂；原本「不一致就拒絕、不改用新 ID」不再適用，因為兩個 ID 指的是同一份設定檔）。

## 狀態

- 2026-10-30：已核准；實作 PR #196。生效需要 Owner 合併、更新 stack `ai-quant-lab-paper-host` 與 `ai-quant-lab-research`，並在 Paper 空手時安裝一次含 `import-release` 的控制包（這一次仍以舊的 `build-release` 在 14:30 後建置）。第一次實機建置與匯入 `not_observed`。
