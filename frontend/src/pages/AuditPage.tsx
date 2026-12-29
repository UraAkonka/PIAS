import React, { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import { Badge, ErrorBox } from "../components";
import { AuditRecord } from "../types";

export default function AuditPage() {
  const [data, setData] = useState<{ total: number; items: AuditRecord[] } | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [filters, setFilters] = useState({ actor_id: "", action: "", resource_type: "", outcome: "" });

  async function load() {
    try {
      const params = new URLSearchParams({ limit: "200" });
      Object.entries(filters).forEach(([k, v]) => { if (v) params.set(k, v); });
      setData(await api(`/api/v1/audit?${params.toString()}`));
      setError(null);
    } catch (e) { setError(e as ApiError); }
  }
  useEffect(() => { load(); }, []);

  return (
    <div>
      <ErrorBox error={error} />
      <div className="card">
        <div className="row between">
          <h2 style={{ margin: 0 }}>Журнал аудита (AC-09)</h2>
          <span className="muted small">Всего записей: {data?.total ?? "—"}</span>
        </div>
        <div className="row" style={{ marginTop: 12 }}>
          <input placeholder="Пользователь (actor_id)" value={filters.actor_id} onChange={(e) => setFilters({ ...filters, actor_id: e.target.value })} />
          <input placeholder="Действие (action)" value={filters.action} onChange={(e) => setFilters({ ...filters, action: e.target.value })} />
          <input placeholder="Тип ресурса" value={filters.resource_type} onChange={(e) => setFilters({ ...filters, resource_type: e.target.value })} />
          <input placeholder="Исход (success/denied/failure)" value={filters.outcome} onChange={(e) => setFilters({ ...filters, outcome: e.target.value })} />
          <button className="primary" onClick={load}>Применить</button>
        </div>
        <table style={{ marginTop: 12 }}>
          <thead><tr><th>#</th><th>Время</th><th>Пользователь</th><th>Сервис</th><th>Действие</th><th>Ресурс</th><th>Исход</th><th>Корреляция</th></tr></thead>
          <tbody>
            {(data?.items || []).map((r) => (
              <tr key={r.record_id}>
                <td>{r.seq}</td>
                <td className="small">{new Date(r.occurred_at).toLocaleString("ru-RU")}</td>
                <td><b>{r.actor_id}</b><div className="muted small">{(r.actor_roles || []).join(", ")}</div></td>
                <td>{r.service}</td>
                <td>{r.action}</td>
                <td className="small">{r.resource_type}{(r.details && (r.details as any).number) ? <b style={{ marginLeft: 6 }}>№{(r.details as any).number}</b> : null}{r.resource_id ? <div className="mono muted">{r.resource_id}</div> : null}</td>
                <td><Badge status={r.outcome} /></td>
                <td className="mono small">{r.correlation_id || "—"}</td>
              </tr>
            ))}
            {(!data || data.items.length === 0) && <tr><td colSpan={8} className="muted">Записей нет</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  );
}
