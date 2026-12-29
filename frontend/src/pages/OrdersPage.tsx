import React, { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import { getUserRoles } from "../auth";
import { ActiveOrdersToggle, Badge, ErrorBox, isActiveOrderStatus } from "../components";
import { Deal, formatMoney, Order } from "../types";

export default function OrdersPage() {
  const roles = getUserRoles();
  const isStaff = roles.some((r) => ["manager", "admin", "supply"].includes(r));
  const [orders, setOrders] = useState<Order[]>([]);
  const [deals, setDeals] = useState<Deal[]>([]);
  const [error, setError] = useState<ApiError | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [showActive, setShowActive] = useState(true);

  async function load() {
    try {
      setOrders(await api<Order[]>("/api/v1/orders"));
      try { setDeals(await api<Deal[]>("/api/v1/deals")); } catch { setDeals([]); }
      setError(null);
    } catch (e) {
      setError(e as ApiError);
    }
  }
  useEffect(() => { load(); const t = setInterval(load, 5000); return () => clearInterval(t); }, []);

  async function complete(o: Order) {
    if (!confirm(`Выдать заказ ${o.number}? Резерв будет списан, сделка зафиксирована.`)) return;
    try {
      const res = await api<Order>(`/api/v1/orders/${o.order_id}/complete`, { method: "POST" });
      setMessage(`Заказ ${res.number}: статус ${res.status}`);
      load();
    } catch (e) { setError(e as ApiError); }
  }

  async function cancel(o: Order) {
    if (!confirm(`Отменить заказ ${o.number}? Резерв будет освобождён.`)) return;
    try {
      await api(`/api/v1/orders/${o.order_id}/cancel`, { method: "POST" });
      load();
    } catch (e) { setError(e as ApiError); }
  }

  return (
    <div>
      <ErrorBox error={error} />
      {message && <div className="alert ok">{message}</div>}
      <div className="card">
        <div className="row between">
          <h2 style={{ margin: 0 }}>Заказы (AC-05)</h2>
          <ActiveOrdersToggle active={showActive} onChange={setShowActive} />
        </div>
        <table>
          <thead>
            <tr>
              <th>Номер / создан</th><th>Статус</th><th className="right">Сумма</th>
              <th>Срок выдачи</th><th>Резерв</th><th>Действия</th>
            </tr>
          </thead>
          <tbody>
            {orders.filter((o) => !showActive || isActiveOrderStatus(o.status)).map((o) => (
              <React.Fragment key={o.order_id}>
                <tr>
                  <td>
                    <b>{o.number}</b>
                    <div className="muted small">{o.created_at ? new Date(o.created_at).toLocaleString("ru-RU") : ""}</div>
                    <div className="mono muted">{o.order_id}</div>
                  </td>
                  <td>
                    <Badge status={o.status} />
                    {o.last_error && <div className="small" style={{ color: "var(--err)" }}>{o.last_error}</div>}
                  </td>
                  <td className="right">{formatMoney(o.price_snapshot?.total_amount)}</td>
                  <td>{o.required_at ? new Date(o.required_at).toLocaleString("ru-RU") : "—"}</td>
                  <td className="mono small">{o.reservation_id || "—"}</td>
                  <td>
                    <div className="row">
                      <button onClick={() => setExpanded(expanded === o.order_id ? null : o.order_id)}>Состав</button>
                      {isStaff && o.status === "READY" && <button className="primary" onClick={() => complete(o)}>Выдать</button>}
                      {isStaff && o.status === "COMPLETING" && <button onClick={() => complete(o)}>Повторить выдачу</button>}
                      {o.status !== "COMPLETED" && o.status !== "CANCELLED" && o.status !== "COMPLETING" && (
                        <button className="danger" onClick={() => cancel(o)}>Отменить</button>
                      )}
                    </div>
                  </td>
                </tr>
                {expanded === o.order_id && (
                  <tr>
                    <td colSpan={6} style={{ background: "#f8fafd" }}>
                      <table>
                        <thead><tr><th>SKU</th><th>Компонент</th><th className="right">Кол-во</th><th className="right">Цена (снимок)</th><th className="right">Себестоимость</th></tr></thead>
                        <tbody>
                          {o.items.map((i) => (
                            <tr key={i.part_id}>
                              <td className="mono">{i.sku}</td><td>{i.name}</td>
                              <td className="right">{i.qty}</td><td className="right">{formatMoney(i.price)}</td>
                              <td className="right">{i.cost != null ? formatMoney(i.cost) : "—"}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                      <div className="small muted" style={{ marginTop: 6 }}>
                        Снимок цены зафиксирован {o.price_snapshot?.captured_at ? new Date(o.price_snapshot.captured_at).toLocaleString("ru-RU") : "—"};
                        себестоимость: {formatMoney(o.price_snapshot?.total_cost)}; версия конфигурации: {o.configuration_version}
                      </div>
                    </td>
                  </tr>
                )}
              </React.Fragment>
            ))}
            {orders.filter((o) => !showActive || isActiveOrderStatus(o.status)).length === 0 && <tr><td colSpan={6} className="muted">{showActive ? "Актуальных заказов нет" : "Заказов нет"}</td></tr>}
          </tbody>
        </table>
      </div>

      <div className="card">
        <h2>Сделки</h2>
        <table>
          <thead><tr><th>Завершена</th><th>Заказ</th><th className="right">Сумма</th></tr></thead>
          <tbody>
            {deals.map((d) => (
              <tr key={d.deal_id}>
                <td>{new Date(d.completed_at).toLocaleString("ru-RU")}</td>
                <td className="mono">{d.order_id}</td>
                <td className="right">{formatMoney(d.amount)}</td>
              </tr>
            ))}
            {deals.length === 0 && <tr><td colSpan={3} className="muted">Сделок нет</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  );
}
