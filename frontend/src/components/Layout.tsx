import { Gamepad2, LayoutGrid, Monitor, Moon, Plus, Sun } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, NavLink, Outlet } from "react-router";
import { api } from "../api/client";

type BackendState = "checking" | "online" | "offline";

function BackendStatus() {
  const [state, setState] = useState<BackendState>("checking");
  const [version, setVersion] = useState("");

  useEffect(() => {
    let cancelled = false;
    const check = () =>
      api
        .health()
        .then((h) => {
          if (cancelled) return;
          setState("online");
          setVersion(h.version);
        })
        .catch(() => !cancelled && setState("offline"));
    check();
    const timer = setInterval(check, 15000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, []);

  const label = state === "online" ? `Backend online · v${version}` : state === "offline" ? "Backend offline" : "Connecting…";
  return (
    <div className={`backend-status status-${state}`}>
      <span className="backend-dot" />
      {label}
    </div>
  );
}

type Theme = "system" | "light" | "dark";
const THEME_KEY = "kreator-theme";

function readTheme(): Theme {
  try {
    const saved = localStorage.getItem(THEME_KEY);
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    // Storage unavailable; fall back to system.
  }
  return "system";
}

function ThemeToggle() {
  const [theme, setTheme] = useState<Theme>(readTheme);

  useEffect(() => {
    const root = document.documentElement;
    if (theme === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", theme);
    try {
      if (theme === "system") localStorage.removeItem(THEME_KEY);
      else localStorage.setItem(THEME_KEY, theme);
    } catch {
      // Ignore storage failures.
    }
  }, [theme]);

  const options: { value: Theme; icon: typeof Sun; label: string }[] = [
    { value: "light", icon: Sun, label: "Light theme" },
    { value: "system", icon: Monitor, label: "System theme" },
    { value: "dark", icon: Moon, label: "Dark theme" },
  ];

  return (
    <div className="theme-toggle" role="radiogroup" aria-label="Theme">
      {options.map(({ value, icon: Icon, label }) => (
        <button
          key={value}
          role="radio"
          aria-checked={theme === value}
          aria-label={label}
          title={label}
          className={theme === value ? "selected" : ""}
          onClick={() => setTheme(value)}
        >
          <Icon size={14} />
        </button>
      ))}
    </div>
  );
}

export function Layout() {
  return (
    <div className="app">
      <aside className="sidebar">
        <Link to="/" className="brand">
          <span className="brand-mark">
            <Gamepad2 size={18} />
          </span>
          <span className="brand-name">Kreator</span>
        </Link>
        <nav className="nav">
          <NavLink to="/" end className="nav-link">
            <LayoutGrid size={18} />
            <span>Studio</span>
          </NavLink>
          <NavLink to="/new" className="nav-link">
            <Plus size={18} />
            <span>New game</span>
          </NavLink>
        </nav>
        <div className="sidebar-footer">
          <BackendStatus />
          <ThemeToggle />
        </div>
      </aside>
      <main className="main">
        <Outlet />
      </main>
    </div>
  );
}
