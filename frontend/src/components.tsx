import React, { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { AUTH_DISABLED, getUsername, getUserRoles, logout } from "./auth";

const NAV: { to: string; label: string; icon: string; roles: string[] }[] = [
  { to: "/", label: "Главная", icon: "🏠", roles: [] },
  { to: "/catalog", label: "Каталог", icon: "🗂️", roles: [] },
  { to: "/warehouse", label: "Склад и поставки", icon: "📦", roles: ["supply", "admin", "manager"] },
  { to: "/requests", label: "Заявки", icon: "📝", roles: [] },
  { to: "/configurator", label: "Конфигуратор ПК", icon: "🖥️", roles: [] },
  { to: "/orders", label: "Заказы и сделки", icon: "🧾", roles: [] },
  { to: "/assembly", label: "Сборка и тесты", icon: "🔧", roles: ["engineer", "manager", "admin"] },
  { to: "/analytics", label: "Аналитика и KPI", icon: "📊", roles: ["management", "admin", "manager", "supply", "engineer"] },
  { to: "/audit", label: "Журнал аудита", icon: "🛡️", roles: ["admin", "management"] },
];

const DEMO_ROLES: { value: string; label: string }[] = [
  { value: "client", label: "Клиент" },
  { value: "manager", label: "Менеджер продаж" },
  { value: "supply", label: "Снабжение / склад" },
  { value: "engineer", label: "Инженер-сборщик" },
  { value: "management", label: "Руководство" },
  { value: "admin", label: "Администратор" },
];

const ROLE_LABELS: Record<string, string> = {
  client: "Клиент",
  manager: "Менеджер продаж",
  supply: "Снабжение / склад",
  engineer: "Инженер-сборщик",
  management: "Руководство",
  admin: "Администратор",
};

export function Layout() {
  const roles = getUserRoles();
  const username = getUsername();
  const location = useLocation();
  const navigate = useNavigate();
  const [demoRole, setDemoRole] = useState(localStorage.getItem("ias_demo_role") || "client");
  // Переключатель ролей показываем только для демо-сессии (вход кнопкой «Демо-роли»),
  // а не для пользователя, который вошёл по логину/паролю или зарегистрировался.
  const [isDemoSession, setIsDemoSession] = useState(localStorage.getItem("ias_demo_session") === "1");

  useEffect(() => {
    if (!AUTH_DISABLED) {
      if (!getUsername() || username === "user") {
        navigate("/login");
      }
    }
  }, [navigate, username]);

  const title = NAV.find((n) => n.to === location.pathname)?.label || "ИАС сборки ПК";
  const visible = NAV.filter((n) => n.roles.length === 0 || n.roles.some((r) => roles.includes(r)));

  function changeDemoRole(role: string) {
    localStorage.setItem("ias_demo_role", role);
    localStorage.setItem("ias_demo_session", "1");
    const map: Record<string, string> = {
      client: "client1", manager: "manager", supply: "supply",
      engineer: "engineer", management: "director", admin: "admin",
    };
    localStorage.setItem("ias_demo_user", map[role] || role);
    setDemoRole(role);
    window.location.reload();
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <Link to="/" className="brand">
          <span className="brand-mark">ИАС</span>
          <span>
            Сборка ПК
            <small>Информационно-аналитическая система</small>
          </span>
        </Link>
        <nav>
          {visible.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.to === "/"} className={({ isActive }) => (isActive ? "active" : "")}>
              <span className="nav-icon">{n.icon}</span>
              {n.label}
            </NavLink>
          ))}
        </nav>
        <div className="who">
          <div className="who-name">
            <span className="avatar">{(username || "?").slice(0, 1).toUpperCase()}</span>
            <span>
              <b>{username}</b>
              <small>{roles.filter((r) => r !== "offline_access" && r !== "uma_authorization").map((r) => ROLE_LABELS[r] || r).join(", ") || "—"}</small>
            </span>
          </div>
          {AUTH_DISABLED ? (
            <>
              {isDemoSession && (
                <select value={demoRole} onChange={(e) => changeDemoRole(e.target.value)} className="role-select" title="Сменить роль (демо-режим)">
                  {DEMO_ROLES.map((r) => (
                    <option key={r.value} value={r.value}>{r.label}</option>
                  ))}
                </select>
              )}
              <button className="link logout" onClick={() => { localStorage.removeItem("ias_demo_user"); localStorage.removeItem("ias_demo_role"); localStorage.removeItem("ias_demo_name"); localStorage.removeItem("ias_demo_session"); window.location.href = "/login"; }}>Выйти</button>
            </>
          ) : (
            <button className="link logout" onClick={() => logout()}>Выйти</button>
          )}
        </div>
      </aside>
      <div className="main">
        <header className="topbar">
          <h1>{title}</h1>
          <span className="spacer" />
          <Link to="/configurator" className="btn primary">+ Подобрать ПК</Link>
        </header>
        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}

export function RequireRole({ roles, children }: { roles: string[]; children: React.ReactNode }) {
  const userRoles = getUserRoles();
  if (!roles.some((r) => userRoles.includes(r))) {
    return (
      <div className="card access-denied">
        <div className="access-icon">🔒</div>
        <h2>Раздел недоступен</h2>
        <p className="muted">
          У вашей роли нет доступа к этому разделу. Требуются роли:{" "}
          {roles.map((r) => ROLE_LABELS[r] || r).join(", ")}.
        </p>
        <p className="small muted">В демо-режиме роль можно переключить в левом нижнем углу.</p>
        <div className="row" style={{ justifyContent: "center", marginTop: 14 }}>
          <Link to="/" className="btn primary">На главную</Link>
          <Link to="/catalog" className="btn">В каталог</Link>
        </div>
      </div>
    );
  }
  return <>{children}</>;
}

export function ErrorBox({ error }: { error: any }) {
  if (!error) return null;
  return (
    <div className="alert err">
      <b>{error.code || "Ошибка"}:</b> {error.message || String(error)}
      {error.details && (
        <details className="raw">
          <summary>Подробности</summary>
          <pre>{JSON.stringify(error.details, null, 2)}</pre>
        </details>
      )}
    </div>
  );
}

export function Badge({ status }: { status: string }) {
  const ok = ["CONFIRMED", "READY", "COMPLETED", "DONE", "APPROVED", "ACTIVE", "success"].includes(status);
  const warn = ["PENDING", "IN_PROGRESS", "RESERVING", "COMPLETING", "TESTING", "DRAFT", "NEW"].includes(status);
  const err = ["FAILED", "CANCELLED", "REJECTED", "RELEASED", "WRITTEN_OFF", "denied"].includes(status);
  const cls = ok ? "ok" : warn ? "warn" : err ? "err" : "gray";
  return <span className={`badge ${cls}`}>{STATUS_TEXT[status] || status}</span>;
}

const STATUS_TEXT: Record<string, string> = {
  NEW: "Новая",
  ORDERED: "Заказана",
  CANCELLED: "Отменена",
  DRAFT: "Черновик",
  APPROVED: "Согласована",
  RESERVING: "Резервирование",
  CONFIRMED: "Подтверждён",
  IN_ASSEMBLY: "В сборке",
  READY: "Готов к выдаче",
  COMPLETING: "Оформление выдачи",
  COMPLETED: "Завершён",
  PENDING: "Ожидает",
  IN_PROGRESS: "В работе",
  TESTING: "Тестирование",
  DONE: "Выполнено",
  FAILED: "Неуспешно",
  ACTIVE: "Активен",
  RELEASED: "Освобождён",
  WRITTEN_OFF: "Списан",
};

/** Кнопка-переключатель «Актуальные заказы»: скрывает завершённые и отменённые. */
export function ActiveOrdersToggle({ active, onChange }: { active: boolean; onChange: (v: boolean) => void }) {
  return (
    <button
      className={active ? "primary" : ""}
      onClick={() => onChange(!active)}
      title="Скрыть выполненные и отменённые заказы"
      style={{ whiteSpace: "nowrap" }}
    >
      {active ? "✓ Актуальные заказы" : "Актуальные заказы"}
    </button>
  );
}

export const FINISHED_ORDER_STATUSES = ["COMPLETED", "CANCELLED"];
export function isActiveOrderStatus(status: string | undefined | null): boolean {
  return !status || !FINISHED_ORDER_STATUSES.includes(status);
}
