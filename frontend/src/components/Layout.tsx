import { NavLink, Outlet } from "react-router-dom";
import { Icon } from "./ui";

const TABS = [
  { to: "/", label: "Library", icon: "library" },
  { to: "/browse", label: "Browse", icon: "compass" },
  { to: "/downloads", label: "Downloads", icon: "download" },
  { to: "/settings", label: "Settings", icon: "settings" },
] as const;

/** Four top-level areas: a side rail on wide screens, a bottom tab bar on phones. */
export default function Layout() {
  return (
    <div className="shell">
      <nav className="tabs" aria-label="Main">
        <div className="brand">
          <img src="/icon.svg" alt="" width={28} height={28} />
          <span>Honkura</span>
        </div>
        {TABS.map((t) => (
          <NavLink key={t.to} to={t.to} end={t.to === "/"} className="tab">
            <Icon name={t.icon} />
            <span>{t.label}</span>
          </NavLink>
        ))}
      </nav>
      <main className="content">
        <Outlet />
      </main>
    </div>
  );
}
