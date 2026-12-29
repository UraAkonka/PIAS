import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api";
import { getUserRoles } from "../auth";
import { ActiveOrdersToggle, Badge, ErrorBox, isActiveOrderStatus } from "../components";
import { ClientRequest, formatMoney } from "../types";

export default function RequestsPage() {
  const roles = getUserRoles();
  const isStaff = roles.some((r) => ["manager", "admin"].includes(r));
  const isEngineer = roles.includes("engineer");
  const canCreate = roles.some((r) => ["client", "manager", "admin"].includes(r));
  const [requests, setRequests] = useState<ClientRequest[]>([]);
  const [ordersByRequest, setOrdersByRequest] = useState<Record<string, string>>({});
  const [orderStatusByRequest, setOrderStatusByRequest] = useState<Record<string, string>>({});
  const [showActive, setShowActive] = useState(true);
  const [error, setError] = useState<ApiError | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [form, setForm] = useState({ budget: "80000", purpose: "Игровой ПК", comment: "" });

  async function load() {
    try {
      setRequests(await api<ClientRequest[]>("/api/v1/requests"));
      try {
        const orders = await api<any[]>("/api/v1/orders");
        const map: Record<string, string> = {};
        const smap: Record<string, string> = {};
        for (const o of orders) if (o.request_id) { map[o.request_id] = o.number; smap[o.request_id] = o.status; }
        setOrdersByRequest(map);
        setOrderStatusByRequest(smap);
      } catch { /* ignore */ }
      setError(null);
    } catch (e) {
      setError(e as ApiError);
    }
  }
  useEffect(() => { load(); }, []);

  async function createRequest(e: React.FormEvent) {
    e.preventDefault();
    try {
      const r = await api<ClientRequest>("/api/v1/requests", {
        method: "POST",
        body: { budget: Math.round(parseFloat(form.budget) * 100), purpose: form.purpose, comment: form.comment, preferences: {} },
      });
      setMessage(`Заявка создана: ${r.id}`);
      load();
    } catch (err) {
      setError(err as ApiError);
    }
  }

  async function setStatus(id: string, status: string) {
    try {
      await api(`/api/v1/requests/${id}/status`, { method: "PATCH", body: { status } });
      load();
    } catch (err) {
      setError(err as ApiError);
    }
  }

  return (
    <div>
      <ErrorBox error={error} />
      {message && <div className="alert ok">{message}</div>}

      {isEngineer && (
        <div className="alert info">
          Заявки клиентов с суммой, по которым ещё нет конфигурации. Нажмите «Сконфигурировать» — соберите ПК,
          и заказ сразу поступит в сборку.
        </div>
      )}

      {canCreate && (
        <div className="card">
          <h2>Новая заявка на подбор ПК (AC-03)</h2>
          <form onSubmit={createRequest}>
            <div className="grid cols-3">
              <label className="field">Бюджет, ₽<input required type="number" min="0" value={form.budget} onChange={(e) => setForm({ ...form, budget: e.target.value })} /></label>
              <label className="field">Назначение<input value={form.purpose} onChange={(e) => setForm({ ...form, purpose: e.target.value })} /></label>
              <label className="field">Комментарий<input value={form.comment} onChange={(e) => setForm({ ...form, comment: e.target.value })} /></label>
            </div>
            <div style={{ marginTop: 10 }}><button className="primary" type="submit">Создать заявку</button></div>
          </form>
        </div>
      )}

      <div className="card">
        <div className="row between">
          <h2 style={{ margin: 0 }}>Заявки</h2>
          <ActiveOrdersToggle active={showActive} onChange={setShowActive} />
        </div>
        <div className="table-wrap">
          <table>
            <thead><tr><th>№ заказа</th><th>Создана</th><th>Назначение</th><th className="right">Бюджет</th><th>Статус</th><th>Действия</th></tr></thead>
            <tbody>
              {requests.filter((r) => {
                if (!showActive) return true;
                const os = orderStatusByRequest[r.id];
                if (os) return isActiveOrderStatus(os);
                return r.status !== "CANCELLED";
              }).map((r) => (
                <tr key={r.id}>
                  <td><b>{ordersByRequest[r.id] ? `№${ordersByRequest[r.id]}` : "—"}</b></td>
                  <td>{new Date(r.created_at).toLocaleString("ru-RU")}<div className="mono muted">{r.id}</div></td>
                  <td>{r.purpose}<div className="muted small">{r.comment}</div></td>
                  <td className="right">{formatMoney(r.budget)}</td>
                  <td><Badge status={r.status} /></td>
                  <td>
                    <div className="row">
                      <Link className="btn" to={`/configurator?request=${r.id}`}>
                        {isEngineer ? "Сконфигурировать" : "Подобрать ПК"}
                      </Link>
                      {isStaff && r.status !== "CANCELLED" && <button className="danger" onClick={() => setStatus(r.id, "CANCELLED")}>Отменить</button>}
                    </div>
                  </td>
                </tr>
              ))}
              {requests.filter((r) => {
                if (!showActive) return true;
                const os = orderStatusByRequest[r.id];
                if (os) return isActiveOrderStatus(os);
                return r.status !== "CANCELLED";
              }).length === 0 && <tr><td colSpan={6} className="muted">{showActive ? "Актуальных заявок нет" : "Заявок нет"}</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
