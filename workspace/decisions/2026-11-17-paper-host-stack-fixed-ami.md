---
decision_schema_version: 1
decision_id: paper-host-stack-fixed-ami-20261117
date: 2026-11-17
owner: Repository Owner
status: approved
decision_source: On 2026-11-17 at 09:39 Taipei the Owner chose "可以,指定成現在這版" on the decision card "更新指令單時,要不要讓我把主機映像指定成現在這一版?" in the project thread (the card was posted at 09:38 Taipei); its stated consequence was "這次起更新指令單都把主機映像填成這台現在用的 10/23 版,其他照舊;我另開一個小 PR 把這條記進決定,今天換版後就能開 D1 的 bot。" and the other options were "先不更新,bot 我自己開" ("指令單維持原樣;每次開、關、查 bot 都要你自己連進主機下指令,我會把指令寫給你。") and "先不更新,bot 也先不開" ("今天照常換版,但 7 個 bot 都先不開,等你之後決定怎麼處理指令單。"). The card recommended the first option and gave the reason "不改主機任何東西,只是不讓 AWS 抓到新版映像而把主機整台換掉;我預覽過,這樣只會動指令單一項。". The message posted with the card said "我先預覽了更新指令單會動到什麼，只預覽、沒有套用。照原本的做法，AWS 會順便把 Paper 主機整台換成新的 11/8 版 Ubuntu，等於主機重來。我已經擋下並把預覽刪掉。原因是範本寫的是「用最新的 Ubuntu」，每次更新都會重新抓。" and "不動主機的做法，是更新時把那一欄指定成這台主機現在用的 10/23 版。這個我也預覽過：只會動指令單一項，內容比現在多 bot 的三個動作，其他一字不差。授權決定書寫的是「參數全部沿用原值」，改填這一欄超出字面，所以要問你。". What the Owner approved is the one sentence of the chosen option; the parameter path, the checks and the limits written below are the Agent's way of carrying it out.
extends: paper-stage-agent-authority-20261112
supersedes_in_part:
  - the words "參數全部沿用原值" in the second condition of item 7 of section 一 of paper-stage-agent-authority-20261112, only for the stack parameter LatestAmiId; every other parameter still keeps its previous value
authority_effect: command_document_stack_updates_pass_the_running_hosts_own_ubuntu_image_for_one_parameter_instead_of_its_previous_value_and_nothing_else_is_widened
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# 更新指令單時，主機映像那一欄固定成主機現在用的那一版

## 背景

`2026-11-12-paper-stage-agent-authority.md` 第一節第 7 項讓 Agent 在條件成立時自己更新指令單（SSM Document `ai-quant-lab-agent-paper-ops`，由 CloudFormation stack `ai-quant-lab-paper-host` 管理）。條件之一是「參數全部沿用原值」，另一條是一律先建 change set、只有指令單一項被修改才執行。那份決定在「狀態」留了一件沒觀察到的事：更新時範本裡主機映像的參數會不會把主機排入替換。

2026-11-17 是那之後第一次要更新指令單（加 `bot-start`、`bot-stop`、`bot-status`，Owner 2026-11-13 核准，`2026-11-13-bot-host-actions-and-market-service.md` 第一節）。Agent 先建 change set 預覽，結果是會。

## 2026-11-17 觀察到的

都是用 AWS 連接器的管理員登入讀到或預覽到的，預覽沒有執行。

| 項目 | 值 |
| --- | --- |
| stack 參數 `LatestAmiId` 的型別 | `AWS::SSM::Parameter::Value<AWS::EC2::Image::Id>`，CloudFormation 每次更新都重新解析 |
| stack 現在記的值 | `/aws/service/canonical/ubuntu/server/24.04/stable/current/arm64/hvm/ebs-gp3/ami-id`（「最新的 Ubuntu 24.04 arm64」） |
| 這個路徑上次更新 stack 時（2026-11-02）解析成 | `ami-07036189f4dcff826` |
| 這個路徑現在解析成 | `ami-0f2c9724963819e8c`（11/8 版；Canonical 在 2026-11-09 20:28 UTC 把路徑指到這一版） |
| 主機 `i-03f68dda93a361e03` 實際用的映像 | `ami-07036189f4dcff826`，2026-10-29 07:59 UTC 開機 |
| Canonical 的固定版本路徑 `/aws/service/canonical/ubuntu/server/24.04/stable/20261023/arm64/hvm/ebs-gp3/ami-id` 解析成 | `ami-07036189f4dcff826`，和主機相同（這個路徑 2026-10-23 建立後沒有改過） |

下面兩次預覽用的都是 `main`（fc78425）的 `deploy/aws-host/template.yaml`（sha256 `ba364f28f458e0ae03b94488d7973e78faeecaa98956a640a26dbc0375a969f3`）：

1. **六個參數全部沿用原值**（那份決定字面上的做法）：change set 有四筆。指令單 `AgentPaperOpsDocument` 被修改；主機 `PaperHost` 因為 `ImageId` 變了被取代；資料磁碟的掛載 `DataVolumeAttachment` 與固定 IP 的綁定 `HostElasticIpAssociation` 跟著被取代。主機被取代是指 AWS 另開一台全新的 Ubuntu 來代替現在這台，現在這台根磁碟上的東西（Host 控制包、`/etc/aiql` 的設定與秘密、已匯入的映像、排程）都不會在新的那台上。這台主機開了終止保護，實際套用會走到哪一步沒有觀察（`not_observed`），也不拿主機去試。Agent 沒有執行，已刪除這份 change set。
2. **`LatestAmiId` 改填上表的固定版本路徑，其餘五個參數沿用原值**：change set 只有一筆，`AgentPaperOpsDocument` 被修改，改的是 `Content`。CloudFormation 對這一筆標的是「視情況取代」（Replacement `Conditional`）；範本對這份指令單設了 `UpdateMethod: NewVersion`，所以實際是替同一份指令單建一個新版本並設成預設，現行的第 7 版就是 2026-11-02 那次 stack 更新這樣建出來的。沒有執行，已刪除。

主機上現行的指令單（第 7 版，sha256 `4a6312182b85f0b22e8be600cbc2750e4bb6095d8705abc695ddec4a1f33d815`）和 `main` 範本裡的指令單逐項比對過：動作清單多三個（`bot-start`、`bot-stop`、`bot-status`，33 個變 36 個），執行的指令多兩行（`bot-status` 不准帶 `argument`；`bot-start`、`bot-stop` 一定要帶 `argument`，都交給 `/usr/local/bin/aiql-agent-paper`），其他完全相同：`argument` 的規則、執行身分、程式路徑、逾時都沒變。

## Owner 決定（2026-11-17）

1. 從這一次起，Agent 照 `2026-11-12-paper-stage-agent-authority.md` 第一節第 7 項更新指令單時，stack 參數 `LatestAmiId` 不沿用原值，改填這台主機現在用的那一版 Ubuntu 映像，也就是上表的固定版本路徑（解析成 `ami-07036189f4dcff826`）。其餘參數照舊全部沿用原值。
2. 第 7 項的其他條件一個字都不變：指令單能放哪些動作仍由 Owner 決定；用的是 `main` 上的範本；一律先建 change set，只有「指令單這一個資源被修改」一筆、沒有任何資源被取代或刪除才執行；執行前把現行與新的指令單逐項比對，只能多出 Owner 點名核准的動作；只用管理員登入、只做這一件事；被 IAM 或對話的自動安全審核擋下時不換身分、不換別的 API，改請 Owner 在主控台按一次；執行後核對主機的 InstanceId 與開機時間沒有變，並用新的指令單跑一次 `status`。

## 做法

這一節是 Agent 為了守住上面兩點自己加的步驟，不是 Owner 的原話。

- 建 change set 之前先讀兩個值：主機現在的映像（EC2 `DescribeInstances` 的 `ImageId`），以及要填的固定版本路徑解析出的映像（SSM `GetParameter`）。兩個相同才建；不同就不建，問 Owner。
- change set 建好後照第 7 項檢查。出現指令單以外的任何一筆，就刪掉 change set、不執行，問 Owner。
- 固定版本路徑解析不出來（例如 Canonical 之後把它移除）時，change set 會在建立階段就失敗，stack 與主機都不會動。這時不改用別的方法，另提方案問 Owner。另一個做法是在範本加一個可以直接填映像 ID 的參數，2026-11-17 也預覽過，同樣只動指令單一項；它要改範本，這次沒有採用。
- 這次更新執行之後，stack 記下的 `LatestAmiId` 就是固定版本路徑。之後即使照字面「沿用原值」也會解析到同一版，但每次仍照上面兩步核對，不假設。
- 本檔只適用於主機 `i-03f68dda93a361e03` 還在用 `ami-07036189f4dcff826` 的期間。主機重建、換機或映像不同之後，本檔不適用，下一次更新指令單前先問 Owner。

## 明確不包含

- 不換主機，不升級主機的 Ubuntu 版本。主機要不要換到新的映像、什麼時候換，是 Owner 的決定（`2026-10-27-aws-paper-host.md`）。
- 不改範本。`deploy/aws-host/template.yaml` 的預設值照舊是「最新的 Ubuntu」，Owner 之後新建主機時照舊拿到最新版。
- 不放寬指令單能放哪些動作。這次更新只加 Owner 2026-11-13 核准的三個 bot 動作。
- 不放寬身分與 API：不直接改 Document，不用 Session Manager 或 `AWS-RunShellScript`，不建或改 IAM。
- 其他種類的 stack 更新（主機規格、磁碟、網路、IAM、備份）照舊由 Owner 做。
- 不是換版許可。換版照 `2026-11-12-paper-stage-agent-authority.md` 第一節第 3 項。
- 不開 Live，不授予任何 Paper 或實單權限，不改任何 Risk 上限。

## 影響檢查

1. 權限、資金與 Live 邊界：都不變。Agent 能更新指令單這件事是 11/12 那份決定給的；本檔只改更新時一個參數填什麼，方向是不讓更新順便換掉主機。
2. Risk、Broker、Execution、Reconciliation：程式不動。指令單新版本生效的那一刻不重啟主機上的任何服務，也不送任何主機指令。
3. Context、Policy、Strategy、CLI Contract：不變。指令單的內容以 `main` 範本為準，`tests/cloud/test_deployment_contract.py` 固定的動作清單不因本檔改變。
4. 部署、排程、回滾與測試：只影響「更新指令單」這一步怎麼建 change set。排程不變。沒有新增程式，所以沒有新增測試；把關的是每次的 change set 與逐項比對。回滾見下。
5. 秘密、通知與資料安全：不變。預覽時把範本暫放在專案 bucket 的 `transfers/stacks/` 下，範本裡沒有秘密；更新完成後刪除。

## Rollback

- 收回這個決定：另立 Decision 寫明取代本檔。之後 Agent 不再用這個做法建 change set，更新指令單回到先問 Owner。
- 已經執行的更新不會自己還原，也不需要還原才安全：stack 記下的固定版本路徑不會讓主機被換掉。要把這一欄改回「最新的 Ubuntu」，等於同意下一次更新替換主機，那是 Owner 的決定。
- 指令單的內容要退回上一版：用上一個 commit 的範本另建 change set，照同樣的檢查執行。

## 狀態

- 2026-11-17 09:39：`approved`。Owner 的選擇見 `decision_source`。
- 2026-11-17 09:45：三份預覽（上面兩份，以及「做法」提到的改範本那一份）都已刪除，stack 沒有待執行的 change set，指令單仍是第 7 版，主機沒有動。
- 第一次照本檔實際更新指令單：`not_observed`，排在 2026-11-17 換版之後。執行結果（change set 的內容、主機 InstanceId 與開機時間、新指令單跑的 `status`）回報給 Owner。
- 2026-11-17 13:58～13:59：第一次照本檔實際更新指令單，已執行，上一行的 `not_observed` 到此結束。執行前：主機 `i-03f68dda93a361e03` 的映像與固定版本路徑解析出的都是 `ami-07036189f4dcff826`；現行指令單（第 7 版）與 `main`（68f4dc8）範本逐項比對，只多 `bot-start`、`bot-stop`、`bot-status`（33 個動作變 36 個，執行的指令多兩行），`argument` 的規則、執行方式、程式路徑與逾時都相同。change set `agent-paper-ops-bot-actions-20261117` 只有一筆：`AgentPaperOpsDocument` 被修改（`Content`）。13:58:37 執行，13:59:12 stack `UPDATE_COMPLETE`。執行後：指令單的預設與最新版本都是第 8 版（sha256 `b0a94f9da4df1dcd820833e98ac220a0b4b61bfd4b3ad6fd58870578d7e59e50`）；主機的 InstanceId、映像與開機時間（2026-10-29 07:59:01 UTC）都沒變，stack 其餘資源沒有動；14:03:17 用第 8 版跑 `status` 成功（release `paper-aws-20261117-bots-68f4dc84`、無鎖、0 口、交易排程開著）；stack 記下的 `LatestAmiId` 現在是固定版本路徑；暫放在 bucket 的範本已刪除。14:08 已在對話回報 Owner，附逐項比對。
