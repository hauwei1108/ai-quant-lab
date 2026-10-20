import { Panel, PanelHeading } from "../../components";
import { formatClock } from "../../format";
import { themeChoices, timeZoneChoices, updateSettings, useSettings } from "../../settings";
import { PageFrame } from "../page-primitives";

export function SettingsPage() {
  const settings = useSettings();
  return (
    <PageFrame page="settings" eyebrow="05 / SETTINGS" title="設定" description="顯示偏好只存在這個瀏覽器，不會送到伺服器，也不會改變任何交易資料。">
      <div className="grid">
        <Panel span={6}>
          <PanelHeading eyebrow="THEME" title="主題" />
          <fieldset className="choice-group">
            <legend>介面主題</legend>
            {themeChoices.map(([value, label]) => (
              <label className="choice" key={value}>
                <input type="radio" name="theme" value={value} checked={settings.theme === value} onChange={() => updateSettings({ theme: value })} />
                {label}
              </label>
            ))}
          </fieldset>
          <p className="panel-note">目前使用：{settings.resolvedTheme === "dark" ? "深色" : "亮色"}。圖表顏色跟著主題切換；損益一律紅賺綠賠，並附上正負號。</p>
        </Panel>
        <Panel span={6}>
          <PanelHeading eyebrow="TIME ZONE" title="顯示時區" />
          <fieldset className="choice-group">
            <legend>時間顯示時區</legend>
            {timeZoneChoices.map(([value, label]) => (
              <label className="choice" key={value}>
                <input type="radio" name="time-zone" value={value} checked={settings.timeZone === value} onChange={() => updateSettings({ timeZone: value })} />
                {label}
              </label>
            ))}
          </fieldset>
          <p className="panel-note" data-testid="zone-sample">目前 {settings.displayTimeZone} · {formatClock(Date.now())}</p>
          <p className="panel-note">只影響時間點（成交、決策、事件時間）。交易日期永遠使用交易所（台北）日期，不隨時區改變。</p>
        </Panel>
      </div>
    </PageFrame>
  );
}
