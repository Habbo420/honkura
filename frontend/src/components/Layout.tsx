import { NavLink, Outlet, useLocation } from "react-router-dom";
import { MagnetPrompt } from "./Websites";
import { useAuth } from "../auth";
import { Icon } from "./ui";

const TABS = [
  { to: "/", label: "Library", icon: "library", admin: false },
  { to: "/browse", label: "Browse", icon: "compass", admin: false },
  { to: "/extensions", label: "Extensions", icon: "puzzle", admin: true },
  { to: "/downloads", label: "Downloads", icon: "download", admin: false },
  { to: "/torrents", label: "Torrents", icon: "magnet", admin: false },
  { to: "/settings", label: "Settings", icon: "settings", admin: false },
];

/** Top-level areas: a side rail on wide screens, a bottom tab bar on phones. Extensions is for admins. */
export default function Layout() {
  const { user } = useAuth();
  const { pathname } = useLocation();
  const tabs = TABS.filter((t) => !t.admin || user?.role === "admin");
  return (
    <div className="shell">
      <nav className="tabs" aria-label="Main">
        <div className="brand">
          <img src="/icon.svg" alt="" width={28} height={28} />
          <span>Honkura</span>
        </div>
        {tabs.map((t) => (
          <NavLink key={t.to} to={t.to} end={t.to === "/"} className="tab">
            <Icon name={t.icon} />
            <span>{t.label}</span>
          </NavLink>
        ))}
      </nav>
      {/* On phones only this area scrolls (the tab bar never moves); a new page starts at the top. */}
      <main className="content" key={pathname}>
        <MagnetPrompt />
        <Outlet />
      </main>
    </div>
  );
}
