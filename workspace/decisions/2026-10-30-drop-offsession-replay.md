---
decision_schema_version: 1
decision_id: paper-drop-offsession-replay-20261030
date: 2026-10-30
owner: Repository Owner
status: approved
decision_source: On 2026-10-30 00:41 Taipei the Owner picked "拿掉,今晚升級" on the decision card asking whether to drop the off-session replay from the paired upgrade, after saying rehearse is not needed "因為我們一定會先dry run".
authority_effect: removes_release_check_only
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# 拿掉切換時的離盤重播

## 情境

`upgrade-paired` 與 `migrate-daily <release>/paused-night-repair-<date>` 在當天日盤還沒開始時，會把最近 7 天內一個已接受的 08:15 決策，用新映像在隔離容器重播一次（`rehearse-offsession`）。新主機還沒有任何一天的決策時，這一步一定失敗，切換因此只能等收盤後做。

## 決定

- 刪除 `rehearse-offsession` 能力、Runtime 的 `rehearse-offsession-selection` 指令與它的證據檢查。離盤切換不再重播過去的決策；盤中切換照舊跑 `rehearse-selector`，有夜盤輸入時照舊跑 `rehearse-night`。
- 理由：Paper 本身就是 dry run，新版本的第一個交易日就是驗證。

## 不變

候選的 SHA 驗證、暫停前空手、Gate、pending、效期、已知失敗回滾與終態不明的保留都不變。Risk、Broker、進出場與 Live 都不變。
