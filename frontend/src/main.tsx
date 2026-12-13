import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, NavLink, Outlet, Route, Routes, useNavigate } from "react-router-dom";
import { auth } from "./api";
import "./styles.css";
import Customers from "./pages/Customers";
import Inbox from "./pages/Inbox";
import Login from "./pages/Login";
import Orders from "./pages/Orders";
import Overview from "./pages/Overview";
import Knowledge from "./pages/Knowledge";
import TestChat from "./pages/TestChat";
import Usage from "./pages/Usage";
import Lab from "./pages/Lab";
import Settings from "./pages/Settings";

const NAV = [
  { to: "/", label: "Overview", icon: "◧" },
  { to: "/inbox", label: "Inbox", icon: "✉" },
  { to: "/orders", label: "Orders", icon: "▤" },
  { to: "/customers", label: "Customers", icon: "☺" },
  { to: "/knowledge", label: "Knowledge", icon: "◫" },
  { to: "/lab", label: "Test lab", icon: "⚗" },
  { to: "/usage", label: "Usage", icon: "$" },
  { to: "/settings", label: "Settings", icon: "⚙" },
];

function Shell() {
  const nav = useNavigate();
  if (!auth.get()) return <Navigate to="/login" replace />;
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="logo">HS</span>
          <div>
            <strong>HelloSquareChat</strong>
            <small>AI support desk</small>
          </div>
        </div>
        <nav>
          {NAV.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.to === "/"} className="navlink">
              <span className="navicon" aria-hidden>{n.icon}</span>
              <span>{n.label}</span>
            </NavLink>
          ))}
          <a className="navlink" href="/chat" target="_blank" rel="noreferrer">
            <span className="navicon" aria-hidden>↗</span>
            <span>Customer view</span>
          </a>
        </nav>
        <button className="ghost logout" onClick={() => { auth.clear(); nav("/login"); }}>Log out</button>
      </aside>
      <main className="content">
        <Outlet />
      </main>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/chat" element={<TestChat />} />
        <Route element={<Shell />}>
          <Route index element={<Overview />} />
          <Route path="inbox" element={<Inbox />} />
          <Route path="inbox/:id" element={<Inbox />} />
          <Route path="orders" element={<Orders />} />
          <Route path="customers" element={<Customers />} />
          <Route path="usage" element={<Usage />} />
          <Route path="lab" element={<Lab />} />
          <Route path="settings" element={<Settings />} />
          <Route path="knowledge" element={<Knowledge />} />
          <Route path="knowledge/s/:key" element={<Knowledge />} />
          <Route path="knowledge/p/:id" element={<Knowledge />} />
          <Route path="products" element={<Navigate to="/knowledge" replace />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  </StrictMode>,
);
