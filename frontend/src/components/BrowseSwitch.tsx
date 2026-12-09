import { NavLink } from "react-router-dom";
import { useAuth } from "../auth";

/** Browse has two tabs, like Mihon: Sources and (for admins) Extensions. */
export default function BrowseSwitch() {
  const { user } = useAuth();
  if (user?.role !== "admin") return null;
  return (
    <nav className="segmented browse-switch" aria-label="Browse">
      <NavLink to="/browse" end className={({ isActive }) => (isActive ? "on" : "")}>Sources</NavLink>
      <NavLink to="/browse/extensions" className={({ isActive }) => (isActive ? "on" : "")}>Extensions</NavLink>
    </nav>
  );
}
