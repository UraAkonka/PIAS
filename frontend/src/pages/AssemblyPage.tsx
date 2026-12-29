import React, { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import { getUserRoles } from "../auth";
import { ActiveOrdersToggle, Badge, ErrorBox } from "../components";
import { Job, TestProtocol } from "../types";

const DEFAULT_TESTS = [
  { name: "POST", passed: true, details: "" },
  { name: "MemTest86", passed: true, details: "" },
  { name: "Стресс-тест CPU/GPU (AIDA64)", passed: true, details: "" },
  { name: "Проверка накопителя (SMART)", passed: true, details: "" },
];

export default function AssemblyPage() {
  const roles = getUserRoles();
  const isEngineer = roles.some((r) => ["engineer", "admin"].includes(r));
  const [jobs, setJobs] = useState<Job[]>([]);
  const [error, setError] = useState<ApiError | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [selected, setSelected] = useState<Job | null>(null);
  const [protocols, setProtocols] = useState<TestProtocol[]>([]);
  const [tests, setTests] = useState(DEFAULT_TESTS);
  const [summary, setSummary] = useState("Все тесты пройдены");
  const [busy, setBusy] = useState(false);
  const [filter, setFilter] = useState<string>("ALL");
  const [showActive, setShowActive] = useState(true);

  async function load() {
    try {
      const list = await api<Job[]>("/api/v1/jobs");
      setJobs(list);
      // Обновляем выбранное задание (статус мог измениться)
      if (selected) {
        const fresh = list.find((j) => j.job_id === selected.job_id);
        if (fresh) setSelected(fresh);
      }
      setError(null);
    } catch (e) { setError(e as ApiError); }
  }
  useEffect(() => { load(); const t = setInterval(load, 5000); return () => clearInterval(t); }, [selected?.job_id]);

  async function openJob(j: Job) {
    setSelected(j);
    try {
      setProtocols(await api<TestProtocol[]>(`/api/v1/jobs/${j.job_id}/tests`));
    } catch { setProtocols([]); }
  }

  async function start(j: Job) {
    setBusy(true);
    try {
      await api(`/api/v1/jobs/${j.job_id}/start`, { method: "POST" });
      setMessage(`Сборка по заказу ${j.order_number} начата`);
      await load();
      if (selected?.job_id === j.job_id) await openJob(j);
    } catch (e) { setError(e as ApiError); }
    finally { setBusy(false); }
  }

  async function submitTests(e: React.FormEvent) {
    e.preventDefault();
    if (!selected) return;
    setBusy(true);
    try {
      const res = await api<TestProtocol>(`/api/v1/jobs/${selected.job_id}/tests`, {
        method: "POST",
        body: { tests, summary, final: true },
      });
      setMessage(res.passed ? "Итоговый тест пройден — задание завершено" : "Тест не пройден — заказ не получит статус «готов»");
      await openJob(selected);
      await load();
    } catch (err) { setError(err as ApiError); }
    finally { setBusy(false); }
  }

  const FINISHED = ["DONE", "FAILED", "CANCELLED"];
  const visibleJobs = jobs.filter((j) => {
    if (showActive && FINISHED.includes(j.status)) return false;
    return filter === "ALL" ? true : j.status === filter;
  });

  return (
    <div>
      <ErrorBox error={error} />
      {message && <div className="alert ok">{message}</div>}

      <div className="card">
        <div className="row between">
          <h2 style={{ margin: 0 }}>Задания сборки (AC-06)</h2>
          <div className="row">
            <ActiveOrdersToggle active={showActive} onChange={setShowActive} />
            <select value={filter} onChange={(e) => setFilter(e.target.value)}>
              <option value="ALL">Все статусы</option>
              <option value="PENDING">Ожидают</option>
              <option value="IN_PROGRESS">В работе</option>
              <option value="DONE">Выполнены</option>
              <option value="FAILED">Неуспешные</option>
            </select>
            <button onClick={load}>Обновить</button>
          </div>
        </div>
        {!isEngineer && (
          <p className="muted small">Просмотр заданий. Взять в работу и фиксировать тесты может инженер-сборщик.</p>
        )}
        <div className="table-wrap" style={{ marginTop: 12 }}>
          <table>
            <thead>
              <tr><th>Заказ</th><th>Статус</th><th>Инженер</th><th>Начато</th><th>Завершено</th><th>Тесты</th><th></th></tr>
            </thead>
            <tbody>
              {visibleJobs.map((j) => (
                <tr key={j.job_id} className={selected?.job_id === j.job_id ? "row-selected" : ""}>
                  <td><b>{j.order_number}</b><div className="mono muted small">{j.order_id}</div></td>
                  <td>
                    <Badge status={j.status} />
                    {j.last_test_passed === false && <div className="small" style={{ color: "var(--err)" }}>тест не пройден</div>}
                  </td>
                  <td>{j.engineer_id || "—"}</td>
                  <td>{j.started_at ? new Date(j.started_at).toLocaleString("ru-RU") : "—"}</td>
                  <td>{j.completed_at ? new Date(j.completed_at).toLocaleString("ru-RU") : "—"}</td>
                  <td>{j.test_attempts} попыт.</td>
                  <td>
                    <div className="row">
                      <button onClick={() => openJob(j)}>Открыть</button>
                      {isEngineer && j.status === "PENDING" && (
                        <button className="primary" disabled={busy} onClick={() => start(j)}>Начать сборку</button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
              {visibleJobs.length === 0 && (
                <tr><td colSpan={7} className="muted">Заданий нет (создаются автоматически при подтверждении заказа)</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {selected && (
        <div className="card">
          <div className="row between">
            <h2 style={{ margin: 0 }}>Задание по заказу {selected.order_number}</h2>
            <Badge status={selected.status} />
          </div>

          <div className="grid cols-4" style={{ marginTop: 12 }}>
            <div className="kpi-tile"><div className="t">Статус</div><div className="v" style={{ fontSize: 16 }}><Badge status={selected.status} /></div></div>
            <div className="kpi-tile"><div className="t">Начато</div><div className="v" style={{ fontSize: 15 }}>{selected.started_at ? new Date(selected.started_at).toLocaleString("ru-RU") : "не начато"}</div></div>
            <div className="kpi-tile"><div className="t">Завершено</div><div className="v" style={{ fontSize: 15 }}>{selected.completed_at ? new Date(selected.completed_at).toLocaleString("ru-RU") : "—"}</div></div>
            <div className="kpi-tile"><div className="t">Попыток тестов</div><div className="v">{selected.test_attempts}</div></div>
          </div>

          {isEngineer && selected.status === "PENDING" && (
            <div style={{ marginTop: 12 }}>
              <button className="primary" disabled={busy} onClick={() => start(selected)}>Начать сборку</button>
            </div>
          )}

          <h3 style={{ marginTop: 18 }}>Что собирать — состав заказа</h3>
          {selected.items && selected.items.length > 0 ? (
            <div className="table-wrap">
              <table>
                <thead><tr><th>Категория</th><th>SKU</th><th>Наименование</th><th className="right">Кол-во</th></tr></thead>
                <tbody>
                  {selected.items.map((it: any, idx: number) => (
                    <tr key={idx}>
                      <td>{it.category || "—"}</td>
                      <td className="mono">{it.sku || "—"}</td>
                      <td><b>{it.name || "—"}</b></td>
                      <td className="right">{it.qty ?? 1}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="muted">Состав не передан в задании.</p>
          )}

          <h3 style={{ marginTop: 18 }}>Протоколы тестирования</h3>
          {protocols.length > 0 ? (
            <div className="table-wrap">
              <table style={{ marginBottom: 12 }}>
                <thead><tr><th>Дата</th><th>Итог</th><th>Тесты</th><th>Резюме</th></tr></thead>
                <tbody>
                  {protocols.map((p) => (
                    <tr key={p.protocol_id}>
                      <td>{new Date(p.tested_at).toLocaleString("ru-RU")}</td>
                      <td><Badge status={p.passed ? "DONE" : "FAILED"} /></td>
                      <td className="small">{p.tests.map((t) => `${t.name}: ${t.passed ? "OK" : "FAIL"}`).join("; ")}</td>
                      <td>{p.summary}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="muted small">Протоколов пока нет.</p>
          )}

          {isEngineer && selected.status !== "DONE" && (
            <form onSubmit={submitTests} style={{ marginTop: 10 }}>
              <h3>Фиксация тестов</h3>
              {tests.map((t, idx) => (
                <div key={idx} className="row" style={{ marginBottom: 6 }}>
                  <label style={{ width: 280 }}>{t.name}</label>
                  <select value={t.passed ? "1" : "0"} onChange={(e) => setTests(tests.map((x, i) => (i === idx ? { ...x, passed: e.target.value === "1" } : x)))}>
                    <option value="1">Пройден</option>
                    <option value="0">Не пройден</option>
                  </select>
                </div>
              ))}
              <label className="field">Резюме<input value={summary} onChange={(e) => setSummary(e.target.value)} /></label>
              <div style={{ marginTop: 10 }}>
                <button className="primary" type="submit" disabled={busy}>Зафиксировать итоговый протокол</button>
              </div>
            </form>
          )}
        </div>
      )}
    </div>
  );
}
