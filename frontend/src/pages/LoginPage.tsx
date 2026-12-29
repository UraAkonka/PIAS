import React, { useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api";
import { AUTH_DISABLED, getUserRoles, login } from "../auth";

const DEMO_USERS: { user: string; role: string; label: string; desc: string }[] = [
  { user: "client1", role: "client", label: "Клиент", desc: "Заявки и свои заказы" },
  { user: "manager", role: "manager", label: "Менеджер продаж", desc: "Заявки, конфигурации, заказы" },
  { user: "supply", role: "supply", label: "Снабжение / склад", desc: "Поставки и остатки" },
  { user: "engineer", role: "engineer", label: "Инженер-сборщик", desc: "Сборка и тестирование" },
  { user: "director", role: "management", label: "Руководство", desc: "KPI и аудит" },
  { user: "admin", role: "admin", label: "Администратор", desc: "Полный доступ" },
];

type Tab = "login" | "register" | "demo";

export default function LoginPage() {
  const roles = getUserRoles();
  const [tab, setTab] = useState<Tab>("login");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [loginForm, setLoginForm] = useState({ username: "", password: "" });
  const [regForm, setRegForm] = useState({
    username: "", password: "", password2: "", full_name: "", email: "", phone: "", consent: true,
  });

  function demoLogin(user: string, role: string) {
    localStorage.setItem("ias_demo_user", user);
    localStorage.setItem("ias_demo_role", role);
    localStorage.setItem("ias_demo_session", "1");
    window.location.href = "/";
  }

  function saveSession(username: string, role: string, fullName: string) {
    localStorage.setItem("ias_demo_user", username);
    localStorage.setItem("ias_demo_role", role);
    localStorage.setItem("ias_demo_name", fullName || username);
    localStorage.removeItem("ias_demo_session");
    window.location.href = "/";
  }

  async function doLogin(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await api<any>("/api/v1/auth/login", {
        method: "POST",
        body: { username: loginForm.username.trim(), password: loginForm.password },
      });
      saveSession(res.user.username, res.user.role, res.user.full_name);
    } catch (err) {
      setError((err as ApiError).message || "Не удалось войти");
    } finally {
      setBusy(false);
    }
  }

  async function doRegister(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setMessage(null);
    if (regForm.username.trim().length < 3) { setError("Логин должен быть не короче 3 символов"); return; }
    if (regForm.password.length < 6) { setError("Пароль должен быть не короче 6 символов"); return; }
    if (regForm.password !== regForm.password2) { setError("Пароли не совпадают"); return; }
    if (!regForm.consent) { setError("Нужно согласие на обработку персональных данных"); return; }
    setBusy(true);
    try {
      const res = await api<any>("/api/v1/auth/register", {
        method: "POST",
        body: {
          username: regForm.username.trim(), password: regForm.password,
          full_name: regForm.full_name.trim(), email: regForm.email.trim(),
          phone: regForm.phone.trim(), consent: regForm.consent,
        },
      });
      saveSession(res.user.username, res.user.role, res.user.full_name);
    } catch (err) {
      setError((err as ApiError).message || "Не удалось зарегистрироваться");
    } finally {
      setBusy(false);
    }
  }

  if (!AUTH_DISABLED && roles.length > 0) {
    return (
      <div className="center-screen">
        <div className="login-box">
          <h1>Вы уже вошли</h1>
          <p>Роли: {roles.join(", ")}</p>
          <Link to="/" className="btn primary">Перейти на главную</Link>
        </div>
      </div>
    );
  }

  return (
    <div className="center-screen">
      <div className="login-box">
        <div className="login-logo">
          <span className="brand-mark">ИАС</span>
          <div>
            <h1 style={{ margin: 0 }}>Сборка ПК под заказ</h1>
            <p style={{ margin: "2px 0 0" }}>Информационно-аналитическая система</p>
          </div>
        </div>

        <div className="tabs" style={{ marginTop: 14 }}>
          <button className={tab === "login" ? "active" : ""} onClick={() => { setTab("login"); setError(null); }}>Вход</button>
          <button className={tab === "register" ? "active" : ""} onClick={() => { setTab("register"); setError(null); }}>Регистрация</button>
          {AUTH_DISABLED && <button className={tab === "demo" ? "active" : ""} onClick={() => { setTab("demo"); setError(null); }}>Демо-роли</button>}
        </div>

        {error && <div className="alert err">{error}</div>}
        {message && <div className="alert ok">{message}</div>}

        {tab === "login" && (
          <form onSubmit={doLogin} style={{ display: "grid", gap: 10 }}>
            <label className="field">Логин
              <input autoFocus value={loginForm.username} onChange={(e) => setLoginForm({ ...loginForm, username: e.target.value })} placeholder="например, client1" />
            </label>
            <label className="field">Пароль
              <input type="password" value={loginForm.password} onChange={(e) => setLoginForm({ ...loginForm, password: e.target.value })} />
            </label>
            <button className="primary" type="submit" disabled={busy || !loginForm.username || !loginForm.password}>
              {busy ? "Вход…" : "Войти"}
            </button>
            <p className="small muted" style={{ textAlign: "center", margin: 0 }}>
              Нет аккаунта? <a href="#" onClick={(e) => { e.preventDefault(); setTab("register"); }}>Зарегистрироваться</a>
            </p>
            {AUTH_DISABLED && <p className="small muted" style={{ textAlign: "center", margin: 0 }}>Демо-пользователи: client1, manager, supply, engineer, director, admin (пароль = логин)</p>}
          </form>
        )}

        {tab === "register" && (
          <form onSubmit={doRegister} style={{ display: "grid", gap: 10 }}>
            <div className="grid cols-2" style={{ gap: 10 }}>
              <label className="field">Логин *
                <input autoFocus value={regForm.username} onChange={(e) => setRegForm({ ...regForm, username: e.target.value })} placeholder="минимум 3 символа" />
              </label>
              <label className="field">ФИО
                <input value={regForm.full_name} onChange={(e) => setRegForm({ ...regForm, full_name: e.target.value })} placeholder="Иванов Иван" />
              </label>
              <label className="field">Пароль *
                <input type="password" value={regForm.password} onChange={(e) => setRegForm({ ...regForm, password: e.target.value })} placeholder="минимум 6 символов" />
              </label>
              <label className="field">Повтор пароля *
                <input type="password" value={regForm.password2} onChange={(e) => setRegForm({ ...regForm, password2: e.target.value })} />
              </label>
              <label className="field">E-mail
                <input type="email" value={regForm.email} onChange={(e) => setRegForm({ ...regForm, email: e.target.value })} />
              </label>
              <label className="field">Телефон
                <input value={regForm.phone} onChange={(e) => setRegForm({ ...regForm, phone: e.target.value })} placeholder="+7…" />
              </label>
            </div>
            <label className="row" style={{ gap: 8, fontSize: 12.5, color: "var(--muted)" }}>
              <input type="checkbox" style={{ width: "auto" }} checked={regForm.consent} onChange={(e) => setRegForm({ ...regForm, consent: e.target.checked })} />
              Согласен на обработку персональных данных
            </label>
            <button className="primary" type="submit" disabled={busy}>
              {busy ? "Регистрация…" : "Зарегистрироваться"}
            </button>
            <p className="small muted" style={{ textAlign: "center", margin: 0 }}>
              Уже есть аккаунт? <a href="#" onClick={(e) => { e.preventDefault(); setTab("login"); }}>Войти</a>
            </p>
          </form>
        )}

        {tab === "demo" && AUTH_DISABLED && (
          <>
            <div className="alert info" style={{ marginTop: 12 }}>
              Демо-режим: выберите роль — откроется рабочее место с нужными правами.
            </div>
            <div style={{ display: "grid", gap: 8 }}>
              {DEMO_USERS.map((u) => (
                <button key={u.user} onClick={() => demoLogin(u.user, u.role)} className="login-role">
                  <b>{u.label}</b>
                  <span className="muted small">{u.desc}</span>
                </button>
              ))}
            </div>
          </>
        )}

        {!AUTH_DISABLED && (
          <button className="primary" style={{ marginTop: 12 }} onClick={() => login()}>Войти через Keycloak</button>
        )}
      </div>
    </div>
  );
}
