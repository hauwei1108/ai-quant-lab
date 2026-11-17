---
decision_schema_version: 1
decision_id: import-clears-old-releases-20261117
date: 2026-11-17
owner: Repository Owner
status: approved
decision_source: On 2026-11-17 at 11:24 Taipei the Owner chose "加上自動清舊版" on the decision card "要不要讓主機自動清掉舊版本,免得硬碟滿了不能換版?" in the project thread (the card was posted on 2026-11-16 at 23:15 Taipei); its stated consequence was "我補完 11/13 停掉的清理程式,你明天中午前選、檢查也過,就跟明天換版一起上。以後每次搬新版就自動刪更舊的,只留現在跑的、前一版和剛搬的。" and the other option was "先不加" ("明天照常換版。照現在的用量,之後大約再換兩次主機就不收新版,到時要像 11/12 那樣由你上主機手動刪舊檔,或那時再補這段程式。"). The card recommended the first option and gave the reason "硬碟剩 11.8 GB,低於 10 GB 主機就不收新版,上次換版用掉約 0.75 GB。清理程式裝上去後下一次才開始清,所以跟明天一起上最保險。". On 2026-11-17 at 03:35 Taipei, before the Owner chose, the Agent wrote in the same thread that the program was ready in pull request 299 and what it removes and keeps, "選「加」的話，之後每次搬新版前會刪掉比現在跑的更舊、又沒在用的版本留下的四樣東西：映像、建版資料夾、控制程式資料夾、永豐連線程式的副本。現在跑的、前一版、Live 骨架用的、比現在新的都留著。中午前選，就跟今天下午的換版一起上。". What the Owner approved is the chosen option as that message explained it; the exact rules below for what is kept and when the cleanup stops are the Agent's implementation of it, checked by tests and the safety review, not the Owner's wording.
extends: one-bot-per-strategy-dry-run-20261113
supersedes_in_part:
  - item 6 of one-bot-per-strategy-dry-run-20261113, only the cleanup half of the stopped step 5 of the first optimization batch; the rest of that item stays stopped
authority_effect: no_change_to_paper_or_live_authority
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# 匯入新版之前，先清掉舊版本留在 Paper 主機上的東西

## 背景

Paper 主機的 `import-release` 在根磁碟剩不到 10 GiB 時拒絕匯入新版（`disk_space_low`）。每換一版，主機上會多留一份 Runtime 映像、建版目錄、控制包目錄與 Host Broker 的副本，合計約 0.75 GiB（2026-11-13 量到的一次），主機上沒有任何程式會刪它們。2026-11-12 曾因此被拒，由 Owner 自己上主機刪舊映像才匯得進去。2026-11-17 匯入一版之後剩 11.4 GiB，離門檻約 1.4 GiB，不到兩次換版的量。

清理原本是優化第一批（`workspace/plans/2026-11-12-batch1-stop-self-locking.md`）第 5 步的一部分，2026-11-13 隨第 3、4、5 步一起停止（`2026-11-13-one-bot-per-strategy-dry-run.md` 第 6 點）。這份決定只把清理這一半拿回來做。

## Owner 決定（2026-11-17）

1. `import-release` 在量硬碟之前，先刪掉舊版本留在主機上、已經沒有任何一版在用的東西：Runtime 映像、建版目錄（`/opt/aiql-paper-build-*`）、控制包目錄（`/opt/aiql-host-control-*`）與 Host Broker 每一版各留一份的副本（`/opt/aiql/host-broker/releases/*`）。被刪的只會是比 Paper 現行那一版更早匯入、而且沒有任何指標指到的版本。
2. 一律保留：`/srv/aiql/deployments/` 裡每個 `*.current`、`*.previous` 指到的映像（Paper 現行、前一版、Live skeleton 等）、上一次匯入的那一版、比 Paper 現行那一版更晚匯入的每一版（可能還在等換版）、這些版本的建版目錄與控制包、主機已安裝的控制包、Host Broker `current` 指到的那一份。
3. 整個不清：有做到一半的換版、控制包安裝或修復（pending 檔存在）、沒有 `paper.current`、任何一個指標不是完整的映像 ID、上一次匯入的紀錄讀不出來、或沒有任何匯入紀錄對得上 Paper 現行的映像。清到一半發現有東西開始了或 `paper.current` 變了，就停在那裡。映像不強制刪除（不用 `-f`），Docker 拒絕就留著。清理失敗不讓匯入失敗。
4. 這份決定只取代 `2026-11-13-one-bot-per-strategy-dry-run.md` 第 6 點裡「第 5 步停止」的清理那一半。第 5 步的另一半（換版失敗自己回原狀、查永豐重試）、第 3、4 步與 B3、B4 照舊停止。
5. 和第一批方案第 5 步的原文「匯入成功後自動清舊映像與舊的建版目錄，只留現行、前一版和等待中的那一版」不同的地方，以這份決定為準：清理在匯入之前做，硬碟已經低於門檻時才清得出空間；多清舊的控制包目錄與 Host Broker 的舊副本；保留的比原文多（Live skeleton 的映像、比現行更新的每一版）。這三點在 Owner 選擇之前已經在對話裡向他說明（見 `decision_source`）。

## 什麼時候開始清

指令單執行的是主機上已安裝的那一份 `/usr/local/bin/aiql-agent-deploy`，它跟著主機安裝的控制包走。所以含這段程式的版本換上主機之後，下一次匯入才第一次清；換上去之前的匯入（包含 2026-11-17 當天匯入這一版的那一次）跑的還是舊程式，不清。決定卡上寫的「清理程式裝上去後下一次才開始清」就是這件事。

## 明確不包含

- 不是 `2026-11-12-paper-stage-agent-authority.md` 第一節第 5 項的「清硬碟」指令單動作：指令單不加動作，Agent 不能單獨下指令清硬碟，清理只隨 `import-release` 發生。
- 不碰 SQLite Evidence、Context、設定、秘密、請求檔與 pending 紀錄；Dashboard 舊映像照原本的規則清。
- 不改換版、復原、Risk、Broker、Execution 的行為，不授予任何 Paper 或 Live 權限。
- 不是換版許可。換版照 `2026-11-12-paper-stage-agent-authority.md` 第一節第 3 項。

## 已知代價

- 被清掉的舊版本不在主機上了，要換回比「前一版」更舊的版本得重新匯入那個 commit。對已清掉的版本下 `migrate-daily`，是暫停 Paper 之後才發現映像不在，照已知失敗還原，Paper 白停一次。`upgrade-paired` 在那一版的控制包也被清掉時會先被拒、不碰 Paper；那一版的控制包和某個還留著的版本相同時（只改文件的 commit 控制包不變），它也是暫停 Paper 之後才發現映像不在，照已知失敗還原，Paper 一樣白停一次（issue 300；讀程式確認，沒有實際跑過）。
- 換版失敗還原之後，`paper.previous` 指的是那個失敗的目標，更早的那一版不再受保護，下一次匯入時會被清掉。
- 匯入了卻一直沒換上去的版本會一直留著，直到 Paper 換到比它更新的版本。Paper 很久不換版而一直匯入時清不出多少空間，匯入照舊以 `disk_space_low` 拒絕，換版之後的下一次匯入才清得掉。
- build 目錄裡的匯入紀錄讀不出映像 ID、控制包 SHA-256 與 commit 的，視同被打斷的匯入留下的，目錄會清掉；它的映像有指標指到時仍然保留。
- 還在跑舊映像的 bot（換版後沒有重開到新版）會讓那個舊映像留著，直到它被重開。
- 主機上還沒有實測過：`not_observed`。session 裡用真的 git 與和主機同一代的 Docker 跑過。主機上第一次清的那次匯入，要看 stderr 的 `cleanup=` 那一行與 `status` 的 `root_avail_kib`。

## 影響檢查

1. 權限、資金與 Live 邊界：無變更。
2. Risk、Broker、Execution、Reconciliation：程式不動。Host Broker 正在服務的那一份與現行、前一版映像的副本不刪。
3. Context、Policy、Strategy、CLI Contract：不變。`import-release` 的參數與 stdout 不變，stderr 多一行 `cleanup=`。
4. 部署、Automation、回滾與測試：只改 `deploy/host/aiql-agent-deploy` 的 `import-release`；換版（`upgrade-paired`）、排程與指令單不變。測試在 `tests/cloud/test_agent_deploy.py`。`safety-reviewer` 的結論與處理寫在 PR 299 的說明。回滾見下。
5. Secret、通知與資料安全：不讀也不刪秘密與設定。

## Rollback

Owner 說一句即可：另開 PR 拿掉 `import-release` 裡呼叫清理的那一行，隨下一次換版生效，並另立 Decision 寫明取代本檔。已經刪掉的舊版本需要時重新匯入。

## 狀態

- 2026-11-17 11:24：`approved`。Owner 的選擇見 `decision_source`。
- 上主機：隨 2026-11-17 收盤後的換版安裝；換版結果在對話回報。
- 主機上第一次清理：`not_observed`，等這一版換上去之後的下一次匯入。
- 2026-11-17 13:55：含這段程式的版本（`main` 68f4dc8，release `paper-aws-20261117-bots-68f4dc84`，控制包 `c461f3c51cb847b43d39fe26dd1f7aaff44f806bbc93db884d94531ca0a3d8c2`）已用 `upgrade-paired` 換上主機（13:51:21～13:55:04，`paper_upgrade_applied`，沒有還原），主機已安裝的 `aiql-agent-deploy` 從這時起帶有清理。主機上第一次清理仍是 `not_observed`，等下一次 `import-release`。
