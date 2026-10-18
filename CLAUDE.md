@AGENTS.md

## Claude Code 入口

- `AGENTS.md` 是唯一的專案作業憲章；本檔只補充 Claude Code 的載入位置，不另立規則。
- 投資 SOP Skill 位於 `skills/<name>/SKILL.md`，依 `AGENTS.md` 與 Workflow 指定的路徑讀取；角色權限位於 `agents/<role>/AGENT.md`。
- 工程類 Skill 位於 `.claude/skills/`，由 Claude Code 自動發現；其適配規則見 `.claude/skills/README.md`。
- `.claude/settings.json` 的 deny 規則是 Repository 版本化的安全底線；個人設定放在不提交的 `.claude/settings.local.json`。
