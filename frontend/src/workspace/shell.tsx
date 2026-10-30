import { useEffect, useRef, useState, type ReactNode } from "react";
import { InfoTip } from "../components";
import { formatClock } from "../format";
import { navLabels, navRoutes, routeHash, routeLabels, type NavRoute, type Route, type RouteName } from "../router";
import { updateSettings, useSettings } from "../settings";
import { usePageStatus, type PageStatus, type StatusTone } from "./page-status";
import { runtimeSummary, useRuntimeStatus, type RuntimeSummary } from "./runtime-status";

function modeBadge(mode: string): string {
  if (mode === "paper") return "PAPER · SIMULATION";
  if (mode === "live") return "LIVE · READ-ONLY";
  return "READ-ONLY";
}

const toneNames: Record<StatusTone, string> = { ok: "正常", warn: "注意", error: "錯誤", unknown: "未知" };

// Simple line icons for the phone bottom bar (presentation attributes only; CSP has no inline styles).
const icons: Record<NavRoute, ReactNode> = {
  home: <><path d="M7 3v18M17 3v18" /><rect x="5" y="7" width="4" height="8" /><rect x="15" y="6" width="4" height="6" /></>,
  dashboard: <><rect x="4" y="4" width="7" height="7" /><rect x="13" y="4" width="7" height="4" /><rect x="13" y="10" width="7" height="10" /><rect x="4" y="13" width="7" height="7" /></>,
  performance: <><path d="M4 20h16" /><path d="M5 16l4.5-5 3.5 3.5L19 7" /></>,
  trades: <><path d="M9 6h11M9 12h11M9 18h11" /><path d="M4.5 6h.01M4.5 12h.01M4.5 18h.01" /></>,
  strategies: <><path d="M12 3l9 5-9 5-9-5z" /><path d="M3 13l9 5 9-5" /></>,
  logs: <><path d="M6 3h8l4 4v14H6z" /><path d="M14 3v4h4M9 12h6M9 16h6" /></>,
};

function NavIcon({ route }: { route: NavRoute }) {
  return (
    <svg className="nav-icon" viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      {icons[route]}
    </svg>
  );
}

// Event time and read time stay separate: a page that reads fine can still show old evidence.
// The pill sits in the navbar row; on phones the same pill is a row under the sticky bar
// that scrolls away (styles.css shows one of the two). The Runtime part is the newest
// Portfolio command in a fixed short form, without a light: it never claims "online".
function StatusPill({ status, runtime }: { status: PageStatus | null; runtime: RuntimeSummary }) {
  const tone = status?.tone ?? "unknown";
  const read = status?.readAt ? formatClock(status.readAt) : "—";
  return (
    <div className={"status-pill tone-" + tone}>
      <span className="status-light" aria-hidden="true" />
      <span className="sr-only">狀態燈：{toneNames[tone]}，</span>
      <span className="pill-label">{status?.label ?? "讀取中"}</span>
      {status?.eventLabel && <span className="pill-part pill-event">{status.eventLabel} {status.eventText ?? "—"}</span>}
      <span className="pill-part pill-read">讀取 {read}</span>
      <span className="pill-part pill-runtime">{runtime.short}</span>
    </div>
  );
}

function ThemeToggle({ className = "", withText = false }: { className?: string; withText?: boolean }) {
  const { resolvedTheme } = useSettings();
  const next = resolvedTheme === "dark" ? "light" : "dark";
  return (
    <button type="button" className={("nav-icon-button theme-toggle " + className).trim()} aria-label="切換主題"
      title={resolvedTheme === "dark" ? "目前深色；切換為亮色" : "目前亮色；切換為深色"} onClick={() => updateSettings({ theme: next })}>
      <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true" focusable="false">
        <circle cx="12" cy="12" r="8" />
        <path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor" />
      </svg>
      {withText && <span aria-hidden="true">{resolvedTheme === "dark" ? "改用亮色" : "改用深色"}</span>}
    </button>
  );
}

function tabTitle(route: Route, status: PageStatus | null): string {
  // FreqUI puts the open trade count in front of the title. Only today's home
  // page knows the position, so other pages keep their own name instead.
  if (route.name === "home" && status && "openCount" in status) {
    return `(${status.openCount === null || status.openCount === undefined ? "—" : status.openCount}) AI Quant Lab`;
  }
  if (route.name === "home") return "AI Quant Lab";
  return routeLabels[route.name] + " · AI Quant Lab";
}

export function Shell({ route, onRefresh, children }: { route: Route; onRefresh: () => void; children: ReactNode }) {
  const mode = (document.body.dataset.mode ?? "unknown").toLowerCase();
  // A day view is the home page for another date.
  const active: RouteName = route.name === "day" ? "home" : route.name;
  const status = usePageStatus(active);
  // Re-rendered on every settled /api/status read (each minute and ↻).
  const runtime = runtimeSummary(useRuntimeStatus(), Date.now());
  const [menuOpen, setMenuOpen] = useState(false);
  const menu = useRef<HTMLDivElement>(null);
  const menuButton = useRef<HTMLButtonElement>(null);

  useEffect(() => { document.title = tabTitle(route, status); }, [route, status]);
  const routeKey = routeHash(route);
  useEffect(() => { setMenuOpen(false); }, [routeKey]);
  useEffect(() => {
    if (!menuOpen) return undefined;
    const outside = (event: PointerEvent) => {
      if (menu.current && !menu.current.contains(event.target as Node)) setMenuOpen(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setMenuOpen(false);
        menuButton.current?.focus();
      }
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [menuOpen]);

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content" onClick={(event) => {
        // The hash is the router's state, so the skip link must not change it.
        event.preventDefault();
        document.getElementById("main-content")?.focus();
      }}>跳到主要內容</a>
      {/* Sticky at every width: the PAPER badge is the only Paper/Live cue and never scrolls away. */}
      <header className="navbar">
        <div className="navbar-brand">
          <h1 className="wordmark"><a href={routeHash({ name: "home" })}>AI Quant Lab</a></h1>
          <span className={"mode-badge mode-" + mode}><span className="sr-only">執行模式：</span>{modeBadge(mode)}</span>
        </div>
        <nav className="navbar-nav" aria-label="Dashboard 主要頁面">
          {navRoutes.map((name) => {
            const current = active === name;
            const { label, short } = navLabels[name];
            return (
              <a key={name} href={routeHash({ name } as Route)} className={"nav-link" + (current ? " is-active" : "")} aria-current={current ? "page" : undefined}>
                <NavIcon route={name} />
                <span className={short === label ? "nav-label" : "nav-label nav-label-long"}>{label}</span>
                {short !== label && <span className="nav-label nav-label-short">{short}</span>}
              </a>
            );
          })}
        </nav>
        <ThemeToggle className="wide-only" />
        <div className="navbar-status">
          <StatusPill status={status} runtime={runtime} />
          {/* The Runtime caveats open by keyboard and tap, not only on hover. */}
          <span className="runtime-info"><InfoTip label="說明：Runtime 指令紀錄" text={runtime.detail} /></span>
          <span className="auto-refresh">每分鐘自動更新</span>
        </div>
        <div className="navbar-actions">
          {/* On Settings, ↻ reads /api/status again (its only data). */}
          <button id="refresh" className="nav-icon-button" type="button" onClick={onRefresh} aria-label="立即重新整理" title="立即重新整理">
            <span aria-hidden="true">↻</span>
          </button>
          <div className="account-menu" ref={menu}>
            <button ref={menuButton} id="account-menu-button" type="button" className="account-button" aria-label="選單"
              aria-expanded={menuOpen} aria-controls={menuOpen ? "account-menu" : undefined} onClick={() => setMenuOpen((open) => !open)}>
              <span className="wide-only account-avatar" aria-hidden="true">AQ</span>
              <span className="wide-only" aria-hidden="true">▾</span>
              <span className="compact-only menu-glyph" aria-hidden="true">≡</span>
            </button>
            {menuOpen && (
              <div id="account-menu" className="account-menu-panel">
                {/* What the navbar has no room for at this width (all of it on phones). */}
                <div className="menu-status">
                  <p><span className={"status-light tone-" + (status?.tone ?? "unknown")} aria-hidden="true" /> {status?.label ?? "讀取中"}</p>
                  {status?.eventLabel && <p>{status.eventLabel} {status.eventText ?? "—"}</p>}
                  <p>讀取 {status?.readAt ? formatClock(status.readAt) : "—"} · 每分鐘自動更新</p>
                  <p>{runtime.line}</p>
                  {runtime.hostUnknown && <p>主機是否在線：UNKNOWN（Dashboard 無法探測主機）</p>}
                  <ThemeToggle className="menu-theme compact-only" withText />
                </div>
                <a className="menu-item" href={routeHash({ name: "settings" })} onClick={() => setMenuOpen(false)}>設定</a>
                <a className="menu-item" href="/cdn-cgi/access/logout">登出</a>
              </div>
            )}
          </div>
        </div>
      </header>
      <div className="phone-status"><StatusPill status={status} runtime={runtime} /></div>
      <main id="main-content" tabIndex={-1}>{children}</main>
    </div>
  );
}
