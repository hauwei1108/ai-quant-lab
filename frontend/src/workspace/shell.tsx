import type { ReactNode } from "react";
import { routeHash, routeLabels, type Route, type RouteName } from "../router";

const navNames: RouteName[] = ["home", "performance", "trades", "strategies", "logs", "settings"];

function modeBadge(mode: string): string {
  if (mode === "paper") return "PAPER · SIMULATION";
  if (mode === "live") return "LIVE · READ-ONLY";
  return "READ-ONLY";
}

export function Shell({ route, onRefresh, children }: { route: Route; onRefresh: () => void; children: ReactNode }) {
  const mode = (document.body.dataset.mode ?? "unknown").toLowerCase();
  // A day view is the home page for another date.
  const active: RouteName = route.name === "day" ? "home" : route.name;
  // Settings only reads this browser's preferences; there is nothing to refresh.
  const refreshable = route.name !== "settings";
  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content" onClick={(event) => {
        // The hash is the router's state, so the skip link must not change it.
        event.preventDefault();
        document.getElementById("main-content")?.focus();
      }}>跳到主要內容</a>
      <header className="topbar">
        <div className="topbar-brand">
          <div className="brand-mark" aria-hidden="true">AQ</div>
          <div className="brand-copy">
            <h1>AI Quant Lab</h1>
            <span>唯讀觀察</span>
          </div>
          <span className={"mode-badge mode-" + mode}><span className="sr-only">執行模式：</span>{modeBadge(mode)}</span>
        </div>
        <nav className="topbar-nav" aria-label="Dashboard 主要頁面">
          {navNames.map((name) => (
            <a key={name} href={routeHash({ name } as Route)} className={"nav-link" + (active === name ? " is-active" : "")} aria-current={active === name ? "page" : undefined}>{routeLabels[name]}</a>
          ))}
        </nav>
        <div className="topbar-actions">
          <button id="refresh" className="button button-primary" type="button" onClick={onRefresh} disabled={!refreshable}
            title={refreshable ? undefined : "這個頁面沒有需要重新讀取的資料"}>
            <span aria-hidden="true">↻</span>立即重新整理
          </button>
          <a className="button button-quiet" href="/auth/logout">登出</a>
        </div>
      </header>
      <main id="main-content" tabIndex={-1}>{children}</main>
    </div>
  );
}
