# Governance → Research／Validation／Portfolio 跨 Session 自主權交接

## 決定

隔夜、跨日夜盤及週末持倉不再列為逐策略人類批准事項。Agent可依活動Mandate，在策略專屬資料、回測、Validation、Risk與Broker能力全部通過後自主決定。

## 當前限制

- 現有`tmf-day-price-shock-night-reversal 0.1.0`仍須05:00前歸零。
- 不修改明日夜盤Context、Protocol或Automation。
- 未來跨Session想法必須建立新策略版本，不能修改或沿用0.1.0資格。
- 第一次Live與實際入金仍由人類批准。

## 接收者下一步

Research Agent可自行提出跨Session策略Candidate；Validation Agent與Portfolio Agent在跨Session專屬Gate通過後可自主啟用Experimental Paper。沒有合格Candidate時不需要為了使用此授權而創造交易。

