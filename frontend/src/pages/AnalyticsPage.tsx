import React, { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, ApiError, graphql } from "../api";
import { getUserRoles } from "../auth";
import { ErrorBox } from "../components";
import { AccessDenied } from "../access";
import { formatMoney, KpiReport, SalesReport } from "../types";

// Все отчёты дашборда отдаются одним GraphQL-запросом к AC-07 (POST /api/v1/graphql)
const ANALYTICS_QUERY = `
  query Analytics {
    kpi { calculatedAt conversionPercent averageOrderValue grossMarginPercent inventoryTurnover avgAssemblyMinutes testSuccessPercent onTimePercent shortagePercent actualDataAt naReasons }
    sales { revenue cost grossMargin grossMarginPercent ordersCompleted ordersConfirmed averageOrderValue currency byDay { dateKey revenue orders cost } actualDataAt }
    stock { items { partId sku name onHand reserved available occurredAt } actualDataAt }
    demand { byCategory { category positions qty revenue } topPurposes { purpose count } actualDataAt }
    assembly { jobsTotal testedJobs passedJobs avgDurationMinutes testSuccessPercent actualDataAt }
  }
`;

const KPI_LABELS: Record<string, { label: string; format: (v: number | null) => string }> = {
  "KPI-01_conversion_percent": { label: "KPI-01 Конверсия заявок в заказы, %", format: (v) => (v == null ? "N/A" : `${v.toFixed(1)} %`) },
  "KPI-02_average_order_value": { label: "KPI-02 Средний чек", format: (v) => (v == null ? "N/A" : formatMoney(v)) },
  "KPI-03_gross_margin_percent": { label: "KPI-03 Валовая маржа, %", format: (v) => (v == null ? "N/A" : `${v.toFixed(1)} %`) },
  "KPI-04_inventory_turnover": { label: "KPI-04 Оборачиваемость запасов", format: (v) => (v == null ? "N/A" : v.toFixed(2)) },
  "KPI-05_avg_assembly_minutes": { label: "KPI-05 Среднее время сборки, мин", format: (v) => (v == null ? "N/A" : v.toFixed(1)) },
  "KPI-06_test_success_percent": { label: "KPI-06 Доля успешных тестов, %", format: (v) => (v == null ? "N/A" : `${v.toFixed(1)} %`) },
  "KPI-07_on_time_percent": { label: "KPI-07 Выполнение в срок, %", format: (v) => (v == null ? "N/A" : `${v.toFixed(1)} %`) },
  "KPI-08_shortage_percent": { label: "KPI-08 Доля дефицитных позиций, %", format: (v) => (v == null ? "N/A" : `${v.toFixed(1)} %`) },
};

export default function AnalyticsPage() {
  const roles = getUserRoles();
  // Кто что видит (совпадает с правами backend):
  // - manager / management / admin — весь дашборд (KPI, продажи, склад, спрос, сборка, ETL)
  // - supply — только склад (отчёт по остаткам)
  // - engineer — только сборка и тесты
  const canAll = roles.some((r) => ["management", "admin", "manager"].includes(r));
  const canStock = canAll || roles.includes("supply");
  const canAssembly = canAll || roles.includes("engineer");
  const canEtl = canAll;

  const [kpi, setKpi] = useState<KpiReport | null>(null);
  const [sales, setSales] = useState<SalesReport | null>(null);
  const [stock, setStock] = useState<any>(null);
  const [demand, setDemand] = useState<any>(null);
  const [assembly, setAssembly] = useState<any>(null);
  const [etl, setEtl] = useState<any>(null);
  const [reconcile, setReconcile] = useState<any>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);

  async function load() {
    try {
      if (canAll) {
        // Один GraphQL-запрос вместо пяти REST-вызовов
        const g = await graphql<any>(ANALYTICS_QUERY);
        const kpiData = g.kpi;
        const kv: Record<string, number | null> = {
          "KPI-01_conversion_percent": kpiData?.conversionPercent ?? null,
          "KPI-02_average_order_value": kpiData?.averageOrderValue ?? null,
          "KPI-03_gross_margin_percent": kpiData?.grossMarginPercent ?? null,
          "KPI-04_inventory_turnover": kpiData?.inventoryTurnover ?? null,
          "KPI-05_avg_assembly_minutes": kpiData?.avgAssemblyMinutes ?? null,
          "KPI-06_test_success_percent": kpiData?.testSuccessPercent ?? null,
          "KPI-07_on_time_percent": kpiData?.onTimePercent ?? null,
          "KPI-08_shortage_percent": kpiData?.shortagePercent ?? null,
        };
        let naReasons: Record<string, string> = {};
        try { naReasons = JSON.parse(kpiData?.naReasons || "{}"); } catch { /* ignore */ }
        const k: KpiReport = {
          calculated_at: kpiData?.calculatedAt || "",
          kpi: kv,
          na_reasons: naReasons,
          actual_data_at: kpiData?.actualDataAt ?? null,
        };
        const s0 = g.sales || {};
        const s: SalesReport = {
          revenue: s0.revenue ?? 0, cost: s0.cost ?? 0, gross_margin: s0.grossMargin ?? 0,
          gross_margin_percent: s0.grossMarginPercent ?? null,
          orders_completed: s0.ordersCompleted ?? 0, orders_confirmed: s0.ordersConfirmed ?? 0,
          average_order_value: s0.averageOrderValue ?? null, currency: s0.currency || "RUB",
          by_day: (s0.byDay || []).map((d: any) => ({ date_key: d.dateKey, revenue: d.revenue, orders: d.orders, cost: d.cost })),
          actual_data_at: s0.actualDataAt ?? null,
        };
        const st = g.stock ? { items: g.stock.items.map((i: any) => ({
          part_id: i.partId, sku: i.sku, name: i.name, on_hand: i.onHand, reserved: i.reserved,
          available: i.available, occurred_at: i.occurredAt,
        })), actual_data_at: g.stock.actualDataAt } : null;
        const d = g.demand ? { by_category: g.demand.byCategory, top_purposes: g.demand.topPurposes, actual_data_at: g.demand.actualDataAt } : null;
        const a = g.assembly ? {
          jobs_total: g.assembly.jobsTotal, tested_jobs: g.assembly.testedJobs, passed_jobs: g.assembly.passedJobs,
          avg_duration_minutes: g.assembly.avgDurationMinutes, test_success_percent: g.assembly.testSuccessPercent,
          actual_data_at: g.assembly.actualDataAt,
        } : null;
        const e = await api("/api/v1/etl/status").catch(() => null);
        setKpi(k); setSales(s); setStock(st); setDemand(d); setAssembly(a); setEtl(e);
        setError(null);
      } else if (canStock) {
        // supply: отчёт по складу доступен
        const st = await api("/api/v1/reports/stock");
        setStock(st);
        setError(null);
      } else if (canAssembly) {
        // engineer: отчёт по сборке доступен
        const a = await api("/api/v1/reports/assembly");
        setAssembly(a);
        setError(null);
      }
    } catch (e) {
      if (canAll) {
        // Фолбэк на REST, если GraphQL-эндпоинт недоступен (старая сборка AC-07)
        try {
          const [k, s, st, d, a, e] = await Promise.all([
            api<KpiReport>("/api/v1/reports/kpi"),
            api<SalesReport>("/api/v1/reports/sales"),
            api("/api/v1/reports/stock"),
            api("/api/v1/reports/demand"),
            api("/api/v1/reports/assembly"),
            api("/api/v1/etl/status").catch(() => null),
          ]);
          setKpi(k); setSales(s); setStock(st); setDemand(d); setAssembly(a); setEtl(e);
          setError(null);
        } catch (e2) { setError(e2 as ApiError); }
      } else {
        setError(e as ApiError);
      }
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => { load(); const t = setInterval(load, 10000); return () => clearInterval(t); }, []);

  async function runReconcile() {
    try {
      setReconcile(await api("/api/v1/etl/reconcile", { method: "POST" }));
    } catch (e) { setError(e as ApiError); }
  }

  // Роль без аналитики — понятная заглушка вместо ошибки 403
  if (!canAll && !canStock && !canAssembly) {
    return (
      <AccessDenied
        title="Аналитика недоступна"
        message="Для вашей роли отчёты и KPI не предусмотрены."
        hint="Доступ к аналитике имеют роли: менеджер продаж, снабжение (склад), инженер-сборщик, руководство, администратор."
      />
    );
  }

  return (
    <div>
      <ErrorBox error={error} />

      {canAll && (
        <div className="card">
          <div className="row between">
            <h2 style={{ margin: 0 }}>KPI (глава 3, AC-07)</h2>
            <div className="row">
              <span className="muted small">Данные актуальны на {kpi?.actual_data_at ? new Date(kpi.actual_data_at).toLocaleString("ru-RU") : "—"}</span>
              <button onClick={load}>Обновить</button>
              <button onClick={runReconcile}>Сверка с AC-05</button>
            </div>
          </div>
          {reconcile && (
            <div className={`alert ${reconcile.ok ? "ok" : "warn"}`} style={{ marginTop: 10 }}>
              Сверка: факты завершённых заказов {formatMoney(reconcile.fact_completed_orders_revenue)} vs сделки AC-05 {formatMoney(reconcile.deals_revenue)} — разница {reconcile.difference == null ? "—" : formatMoney(reconcile.difference)}
            </div>
          )}
          {kpi ? (
            <div className="grid cols-4" style={{ marginTop: 12 }}>
              {Object.entries(KPI_LABELS).map(([key, meta]) => (
                <div className="kpi-tile" key={key}>
                  <div className="t">{meta.label}</div>
                  <div className="v">{meta.format(kpi.kpi[key])}</div>
                  {kpi.kpi[key] == null && kpi.na_reasons?.[key.slice(0, 6)] && (
                    <div className="small muted">{kpi.na_reasons[key.slice(0, 6)]}</div>
                  )}
                </div>
              ))}
            </div>
          ) : (
            <p className="muted" style={{ marginTop: 12 }}>{loading ? "Загрузка…" : "Нет данных"}</p>
          )}
        </div>
      )}

      {canAll && (
        <div className="grid cols-2">
          <div className="card">
            <h2>Выручка по дням</h2>
            {sales && sales.by_day.length > 0 ? (
              <ResponsiveContainer width="100%" height={220}>
                <BarChart data={sales.by_day.map((d) => ({ ...d, label: String(d.date_key) }))}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="label" fontSize={11} />
                  <YAxis fontSize={11} tickFormatter={(v) => `${Math.round(v / 100)}₽`} />
                  <Tooltip formatter={(v: any) => formatMoney(Number(v))} />
                  <Bar dataKey="revenue" fill="#2563eb" name="Выручка" />
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <p className="muted">Нет завершённых заказов</p>
            )}
          </div>
          <div className="card">
            <h2>Спрос по категориям</h2>
            {demand && demand.by_category.length > 0 ? (
              <div className="table-wrap">
                <table>
                  <thead><tr><th>Категория</th><th className="right">Позиций</th><th className="right">Кол-во</th><th className="right">Выручка</th></tr></thead>
                  <tbody>
                    {demand.by_category.map((c: any) => (
                      <tr key={c.category}><td>{c.category}</td><td className="right">{c.positions}</td><td className="right">{c.qty}</td><td className="right">{formatMoney(c.revenue)}</td></tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : <p className="muted">Нет данных</p>}
          </div>
        </div>
      )}

      {(canAll || canAssembly) && (
        <div className="grid cols-2">
          <div className="card">
            <h2>Сборка и тестирование</h2>
            {assembly ? (
              <div className="grid cols-2">
                <div className="kpi-tile"><div className="t">Заданий</div><div className="v">{assembly.jobs_total}</div></div>
                <div className="kpi-tile"><div className="t">Протестировано</div><div className="v">{assembly.tested_jobs}</div></div>
                <div className="kpi-tile"><div className="t">Успешных</div><div className="v">{assembly.passed_jobs}</div></div>
                <div className="kpi-tile"><div className="t">Среднее время, мин</div><div className="v">{assembly.avg_duration_minutes?.toFixed(1) ?? "N/A"}</div></div>
              </div>
            ) : <p className="muted">{loading ? "Загрузка…" : "Нет данных"}</p>}
          </div>
          {canEtl && (
            <div className="card">
              <h2>Загрузка данных (ETL)</h2>
              {etl ? (
                <>
                  <p className="small">Событий применено: {etl.events_applied}; открытых карантинов: {etl.quarantine_open}; ошибок сверки: {etl.reconciliation_errors}; дублей: {etl.duplicate_events}</p>
                  <div className="table-wrap">
                    <table>
                      <thead><tr><th>Запуск</th><th>Принято</th><th>Загружено</th><th>Дубли</th><th>Карантин</th><th>Lag, с</th></tr></thead>
                      <tbody>
                        {etl.runs.slice(0, 5).map((r: any) => (
                          <tr key={r.id}>
                            <td>{new Date(r.started_at).toLocaleTimeString("ru-RU")}</td>
                            <td>{r.events_received}</td><td>{r.events_loaded}</td><td>{r.events_duplicated}</td>
                            <td>{r.events_quarantined}</td><td>{r.max_lag_seconds}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              ) : <p className="muted">Нет данных</p>}
            </div>
          )}
        </div>
      )}

      {(canAll || canStock) && (
        <div className="card">
          <h2>Остатки (последние снимки StockChanged)</h2>
          {stock && stock.items && stock.items.length > 0 ? (
            <div className="table-wrap">
              <table>
                <thead><tr><th>Компонент</th><th className="right">Всего</th><th className="right">Резерв</th><th className="right">Доступно</th><th>Обновлено</th></tr></thead>
                <tbody>
                  {stock.items.map((s: any) => (
                    <tr key={s.part_id}>
                      <td>{s.name || s.part_id}<div className="mono muted small">{s.sku}</div></td>
                      <td className="right">{s.on_hand}</td><td className="right">{s.reserved}</td>
                      <td className="right"><b>{s.available}</b></td>
                      <td>{new Date(s.occurred_at).toLocaleString("ru-RU")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <p className="muted">{loading ? "Загрузка…" : "Нет данных"}</p>}
        </div>
      )}
    </div>
  );
}
