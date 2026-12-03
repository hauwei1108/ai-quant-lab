---
decision_schema_version: 1
decision_id: home-paper-host-20261203
date: 2026-12-03
owner: Repository Owner
status: approved_for_home_paper_host
decision_source: On 2026-12-03 the Owner said in the project chat "決定不續費AWS了 我想換一個比較便宜的方案" (08:45 Taipei), picked "A. 家裡放一台迷你電腦" on the decision card comparing hosts (09:35), then said "裝在我目前這台電腦" (09:37) and picked "可以，一直放家裡開著" on the card that asked whether this laptop can stay on at home on trading days, which the thread had said would approve workspace/plans/2026-12-03-home-host-migration.md (09:40).
supersedes_in_part: aws-paper-host-20261027
authority_effect: no_change_to_paper_or_live_authority
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# Paper 主機搬到 Owner 家裡的筆電

## Owner 決定（2026-12-03）

1. Paper 主機（現在跑七個策略 bot）從 AWS 台北的 EC2 搬到 Owner 目前的 Windows 筆電，在 WSL2 Ubuntu 24.04 裡依 `docs/operations/paper-host.md` 安裝。這取代 `2026-10-27-aws-paper-host.md` 第 1 項的主機位置；其餘核准範圍（Linux＋systemd＋Docker、`aiql-agent-paper` 為唯一控制面、本機建置映像、journald、主機告警 spool、秘密由 Owner 放 `/etc/aiql/secrets`）沿用。
2. Agent 的主機指令改由 GitHub `host-command.yml` 的 `host=home`，經主機上的自架 runner 執行唯一的 sudo 入口 `/usr/local/bin/aiql-agent-host-command`，白名單與 SSM Document `ai-quant-lab-agent-paper-ops` 相同，另加在本機建版的 `build-release`（取代研究機建置與 S3 搬檔）。Owner 專屬動作與讀秘密照舊不在白名單。
3. 切換排在週末、所有 bot 空手時，不停任何開市日。EC2 停機（不刪）留一週當回復路徑；之後刪除 AWS 資源要另問 Owner。
4. 方案與步驟：`workspace/plans/2026-12-03-home-host-migration.md`。

## 已知風險（Owner 已知悉）

- 筆電被帶出門、闔上、關機、睡眠，或家裡停電斷網，那段時間 bot 不跑；Paper 每個開市日都要跑的要求（Owner 2026-11-05）因此依賴這台筆電一直插電開著。
- 家用 IP 會變動；永豐是否接受由 Owner 的 `validate-shioaji` 判定。
- Owner 自己在這台電腦上用永豐 API 金鑰的程式，與 bot 共用同一人 5 條連線的上限。
- 上 Live 前要重新評估家用環境。

## 效果

Paper 與 Live 權限、Risk 上限、策略名單、Broker 都不變。主機換位置不是交易權限。

## 狀態

- 2026-12-03：已核准；指令通道與本機建版的實作走 PR。主機設定、第一次 `build-release`、切換與 AWS 刪除都是 `not_observed`。
