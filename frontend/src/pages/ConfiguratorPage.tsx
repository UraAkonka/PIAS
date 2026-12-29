import React, { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, ApiError, newIdempotencyKey } from "../api";
import { getUserRoles } from "../auth";
import { ActiveOrdersToggle, ErrorBox, isActiveOrderStatus } from "../components";
import {
  CATEGORY_LABELS, ClientRequest, CompatibilityIssue, Component, Configuration, formatMoney, StockInfo,
} from "../types";

const REQUIRED_ORDER: string[] = ["cpu", "motherboard", "memory", "gpu", "psu", "case", "cooler", "storage"];
const PAGE_SIZE = 12;

export default function ConfiguratorPage() {
  const roles = getUserRoles();
  const isStaff = roles.some((r) => ["manager", "admin"].includes(r));
  const [searchParams] = useSearchParams();
  const [components, setComponents] = useState<Component[]>([]);
  const [stock, setStock] = useState<Record<string, StockInfo>>({});
  const [selected, setSelected] = useState<Record<string, string>>({});
  const [qty, setQty] = useState<Record<string, number>>({});
  const [requests, setRequests] = useState<ClientRequest[]>([]);
  const [requestId, setRequestId] = useState<string>(searchParams.get("request") || "");
  const [check, setCheck] = useState<any | null>(null);
  const [saved, setSaved] = useState<Configuration | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Поиск и фильтры по каждой категории
  const [search, setSearch] = useState<Record<string, string>>({});
  const [onlyAvailable, setOnlyAvailable] = useState<Record<string, boolean>>({});
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  // Показывать только совместимые с уже выбранными комплектующими
  const [onlyCompatible, setOnlyCompatible] = useState(true);
  const [savedList, setSavedList] = useState<Configuration[]>([]);
  const [requestOrderStatus, setRequestOrderStatus] = useState<Record<string, string>>({});
  const [showActive, setShowActive] = useState(true);

  useEffect(() => {
    (async () => {
      try {
        const [comps, reqs, ords] = await Promise.all([
          api<Component[]>("/api/v1/components?limit=500"),
          api<ClientRequest[]>("/api/v1/requests").catch(() => []),
          api<any[]>("/api/v1/orders").catch(() => []),
        ]);
        const smap: Record<string, string> = {};
        for (const o of ords) if (o.request_id) smap[o.request_id] = o.status;
        setRequestOrderStatus(smap);
        // Каталог может быть больше 500 — догружаем остальные страницы
        let all = comps;
        for (let off = 500; off < 5000; off += 500) {
          const page = await api<Component[]>(`/api/v1/components?limit=500&offset=${off}`);
          if (!page.length) break;
          all = all.concat(page);
        }
        setComponents(all);
        setRequests(reqs);
        if (!requestId && reqs.length > 0) setRequestId(reqs[0].id);
        // Остатки одним запросом (список), а не по одному на каждый компонент
        try {
          const stockList = await api<StockInfo[]>("/api/v1/stock");
          const map: Record<string, StockInfo> = {};
          for (const s of stockList) map[s.part_id] = s;
          setStock(map);
        } catch { /* ignore */ }
      } catch (e) {
        setError(e as ApiError);
      }
    })();
  }, []);

  // Загружаем сохранённые конфигурации выбранной заявки (версии)
  async function loadSaved(rid: string) {
    if (!rid) { setSavedList([]); return; }
    try {
      setSavedList(await api<Configuration[]>(`/api/v1/configurations?request_id=${encodeURIComponent(rid)}`));
    } catch { setSavedList([]); }
  }
  useEffect(() => { loadSaved(requestId); }, [requestId]);

  const byCategory = useMemo(() => {
    const m: Record<string, Component[]> = {};
    for (const c of components) (m[c.category] ||= []).push(c);
    return m;
  }, [components]);

  /** Проверка совместимости кандидата с уже выбранными комплектующими (по specs). */
  function isCompatible(cat: string, c: Component): boolean {
    const sel = (k: string) => components.find((x) => x.id === selected[k]);
    const cpu = sel("cpu"), mb = sel("motherboard"), mem = sel("memory"), cooler = sel("cooler");
    const psu = sel("psu"), gpu = sel("gpu"), kase = sel("case");
    const s = (x: Component | undefined, k: string) => (x?.specs || {})[k];
    if (cat === "motherboard" && cpu) {
      if (s(cpu, "socket") && s(c, "socket") && s(cpu, "socket") !== s(c, "socket")) return false;
    }
    if (cat === "cpu" && mb) {
      if (s(c, "socket") && s(mb, "socket") && s(c, "socket") !== s(mb, "socket")) return false;
    }
    if (cat === "memory" && mb) {
      const types = s(mb, "ram_types");
      if (Array.isArray(types) && s(c, "ram_type") && !types.includes(s(c, "ram_type"))) return false;
    }
    if (cat === "motherboard" && mem) {
      const types = s(c, "ram_types");
      if (Array.isArray(types) && s(mem, "ram_type") && !types.includes(s(mem, "ram_type"))) return false;
    }
    if (cat === "cooler" && cpu) {
      const sockets = s(c, "sockets");
      if (Array.isArray(sockets) && s(cpu, "socket") && !sockets.includes(s(cpu, "socket"))) return false;
    }
    if (cat === "cpu" && cooler) {
      const sockets = s(cooler, "sockets");
      if (Array.isArray(sockets) && s(c, "socket") && !sockets.includes(s(c, "socket"))) return false;
    }
    if (cat === "motherboard" && kase) {
      const ff = s(c, "form_factor");
      const cases = s(kase, "form_factors");
      if (ff && Array.isArray(cases) && !cases.includes(ff)) return false;
    }
    if (cat === "case" && mb) {
      const ff = s(mb, "form_factor");
      const cases = s(c, "form_factors");
      if (ff && Array.isArray(cases) && !cases.includes(ff)) return false;
    }
    if (cat === "case" && cooler) {
      if (s(cooler, "height_mm") && s(c, "cooler_max_height_mm") && Number(s(cooler, "height_mm")) > Number(s(c, "cooler_max_height_mm"))) return false;
    }
    if (cat === "cooler" && kase) {
      if (s(c, "height_mm") && s(kase, "cooler_max_height_mm") && Number(s(c, "height_mm")) > Number(s(kase, "cooler_max_height_mm"))) return false;
    }
    if (cat === "gpu" && kase) {
      if (s(c, "length_mm") && s(kase, "gpu_max_length_mm") && Number(s(c, "length_mm")) > Number(s(kase, "gpu_max_length_mm"))) return false;
    }
    if (cat === "case" && gpu) {
      if (s(gpu, "length_mm") && s(c, "gpu_max_length_mm") && Number(s(gpu, "length_mm")) > Number(s(c, "gpu_max_length_mm"))) return false;
    }
    if (cat === "psu") {
      const watts = Number(s(c, "watt") || 0);
      const need = Number(s(cpu, "tdp") || 0) + Number(s(gpu, "tdp") || 0) + 100;
      if (watts && need && watts < need) return false;
    }
    return true;
  }

  function filtered(cat: string): Component[] {
    const q = (search[cat] || "").trim().toLowerCase();
    let list = byCategory[cat] || [];
    if (onlyAvailable[cat]) list = list.filter((c) => (stock[c.id]?.available ?? 0) > 0);
    if (onlyCompatible) list = list.filter((c) => isCompatible(cat, c));
    if (q) list = list.filter((c) => `${c.name} ${c.sku} ${c.brand || ""}`.toLowerCase().includes(q));
    return list;
  }

  /** Отфильтрованный и ограниченный список для категории */
  function visibleList(cat: string): Component[] {
    const list = filtered(cat);
    return expanded[cat] ? list : list.slice(0, PAGE_SIZE);
  }

  function totalInCategory(cat: string): number {
    return filtered(cat).length;
  }

  const items = useMemo(
    () => Object.entries(selected).filter(([, id]) => id).map(([cat, id]) => ({ cat, comp: components.find((c) => c.id === id)!, qty: qty[cat] || 1 })).filter((x) => x.comp),
    [selected, components, qty],
  );
  const total = items.reduce((s, i) => s + i.comp.price * i.qty, 0);

  function select(category: string, partId: string) {
    setSelected((s) => ({ ...s, [category]: partId }));
    setCheck(null);
    setSaved(null);
  }

  function payload() {
    return items.map((i) => ({ part_id: i.comp.id, qty: i.qty }));
  }

  async function runCheck() {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const res = await api("/api/v1/configurations/check", { method: "POST", body: { items: payload() } });
      setCheck(res);
      setSaved(null);
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(false);
    }
  }

  async function saveConfiguration() {
    if (!requestId) {
      setError(new ApiError(400, "REQUEST_REQUIRED", "Выберите заявку (создайте её на странице «Заявки»)"));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const cfg = await api<Configuration>("/api/v1/configurations", {
        method: "POST",
        body: { request_id: requestId, items: payload() },
      });
      setSaved(cfg);
      loadSaved(requestId);
      if ((cfg as any).order_id) {
        setMessage(`Заказ ${(cfg as any).order_number || (cfg as any).order_id} оформлен и передан в сборку — инженер получил задание.`);
      } else if (isStaff) {
        setMessage(`Сохранена версия ${cfg.version} спецификации (${cfg.configuration_id}). Согласуйте и оформите заказ.`);
      } else {
        setMessage(`Сохранена версия ${cfg.version} спецификации (${cfg.configuration_id})`);
      }
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(false);
    }
  }

  async function approve() {
    if (!saved) return;
    try {
      const cfg = await api<Configuration>(`/api/v1/configurations/${saved.configuration_id}/approve`, { method: "POST" });
      setSaved(cfg);
      loadSaved(requestId);
      setMessage("Конфигурация согласована");
    } catch (e) {
      setError(e as ApiError);
    }
  }

  async function createOrder() {
    if (!saved) return;
    setBusy(true);
    setError(null);
    try {
      const order = await api("/api/v1/orders", {
        method: "POST",
        idempotencyKey: newIdempotencyKey(),
        body: { request_id: requestId, configuration_id: saved.configuration_id, configuration_version: saved.version },
      });
      setMessage(`Заказ ${order.number} создан (${order.order_id}), статус: ${order.status}`);
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(false);
    }
  }

  const issues: CompatibilityIssue[] = check?.compatibility?.issues || saved?.compatibility?.issues || [];
  const unknown: CompatibilityIssue[] = check?.compatibility?.unknown || saved?.compatibility?.unknown || [];

  return (
    <div>
      <ErrorBox error={error} />
      {message && <div className="alert ok">{message}</div>}

      {savedList.length > 0 && (
        <div className="card">
          <h2>Сохранённые конфигурации заявки</h2>
          <div className="table-wrap">
            <table>
              <thead><tr><th>Версия</th><th>Статус</th><th className="right">Сумма</th><th>Дата</th><th>Состав</th><th></th></tr></thead>
              <tbody>
                {savedList.filter((cfg) => !showActive || !requestOrderStatus[cfg.request_id] || isActiveOrderStatus(requestOrderStatus[cfg.request_id])).map((cfg) => (
                  <tr key={cfg.configuration_id}>
                    <td><b>v{cfg.version}</b></td>
                    <td>{cfg.status}</td>
                    <td className="right">{formatMoney(cfg.total_price)}</td>
                    <td>{cfg.created_at ? new Date(cfg.created_at).toLocaleString("ru-RU") : "—"}</td>
                    <td className="small">{cfg.items.map((i) => `${i.name}`).join(", ")}</td>
                    <td>
                      <button onClick={() => { setSaved(cfg); setCheck(null); }}>Показать</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <div className="card">
        <div className="row between">
          <h2 style={{ margin: 0 }}>Конфигуратор ПК (AC-04)</h2>
          <div className="row">
            <ActiveOrdersToggle active={showActive} onChange={setShowActive} />
            <label className="field">Заявка
              <select value={requestId} onChange={(e) => setRequestId(e.target.value)} style={{ minWidth: 260 }}>
                <option value="">— выберите —</option>
                {requests.filter((r) => !showActive || !requestOrderStatus[r.id] || isActiveOrderStatus(requestOrderStatus[r.id])).map((r) => <option key={r.id} value={r.id}>{r.purpose} · {formatMoney(r.budget)} · {new Date(r.created_at).toLocaleDateString("ru-RU")}</option>)}
              </select>
            </label>
          </div>
        </div>
        <p className="muted small" style={{ marginBottom: 0 }}>
          Выберите по одной позиции в каждой категории. Списки можно фильтровать по названию/SKU и остаткам;
          несовместимые с уже выбранными комплектующие скрываются.
        </p>
        <label className="row" style={{ gap: 6, fontSize: 12.5, color: "var(--muted)", marginTop: 8 }}>
          <input type="checkbox" style={{ width: "auto" }} checked={onlyCompatible} onChange={(e) => setOnlyCompatible(e.target.checked)} />
          Показывать только совместимые с выбранными комплектующие
        </label>
        <div className="grid cols-2" style={{ marginTop: 12 }}>
          {REQUIRED_ORDER.map((cat) => {
            const list = visibleList(cat);
            const totalCat = totalInCategory(cat);
            const selId = selected[cat];
            return (
              <div key={cat}>
                <div className="row between" style={{ marginBottom: 6 }}>
                  <h3 style={{ margin: 0 }}>{CATEGORY_LABELS[cat] || cat} <span className="muted" style={{ fontWeight: 400, textTransform: "none" }}>({totalCat})</span></h3>
                  <div className="row">
                    <label className="row" style={{ gap: 4, fontSize: 12, color: "var(--muted)" }}>
                      <input type="checkbox" checked={!!onlyAvailable[cat]} onChange={(e) => setOnlyAvailable({ ...onlyAvailable, [cat]: e.target.checked })} />
                      в наличии
                    </label>
                  </div>
                </div>
                <input
                  placeholder="Поиск по названию или SKU…"
                  value={search[cat] || ""}
                  onChange={(e) => setSearch({ ...search, [cat]: e.target.value })}
                  style={{ marginBottom: 8 }}
                />
                {list.map((c) => {
                  const isSel = selId === c.id;
                  const st = stock[c.id];
                  const avail = st?.available ?? 0;
                  return (
                    <div key={c.id} className={`part-card ${isSel ? "selected" : ""}`} onClick={() => select(cat, isSel ? "" : c.id)} style={{ cursor: "pointer", opacity: avail <= 0 ? 0.55 : 1 }}>
                      <div className="row between">
                        <div style={{ minWidth: 0 }}>
                          <div className="name">{c.name}</div>
                          <div className="meta">
                            {c.sku}{c.brand ? ` · ${c.brand}` : ""}{Object.keys(c.specs || {}).length > 0 ? " · " + Object.entries(c.specs || {}).slice(0, 3).map(([k, v]) => `${k}=${Array.isArray(v) ? v.join("/") : v}`).join(", ") : ""}
                          </div>
                        </div>
                        <div className="right" style={{ flex: "0 0 auto" }}>
                          <div><b>{formatMoney(c.price)}</b></div>
                          <div className="meta" style={{ color: avail > 0 ? "var(--ok)" : "var(--err)" }}>доступно: {avail}</div>
                        </div>
                      </div>
                    </div>
                  );
                })}
                {list.length === 0 && <div className="muted small">Ничего не найдено</div>}
                {!expanded[cat] && totalCat > PAGE_SIZE && (
                  <button onClick={() => setExpanded({ ...expanded, [cat]: true })} style={{ width: "100%", justifyContent: "center" }}>
                    Показать все ({totalCat})
                  </button>
                )}
                {expanded[cat] && totalCat > PAGE_SIZE && (
                  <button onClick={() => setExpanded({ ...expanded, [cat]: false })} style={{ width: "100%", justifyContent: "center" }}>
                    Свернуть
                  </button>
                )}
              </div>
            );
          })}
        </div>

        <div className="card" style={{ marginTop: 14, background: "#f8fafd" }}>
          <div className="row between">
            <div>
              <b>Итого: {formatMoney(total)}</b>
              <div className="muted small">{items.length} позиций</div>
            </div>
            <div className="row">
              <button onClick={runCheck} disabled={busy || items.length === 0}>Проверить совместимость</button>
              {isStaff ? (
                <button className="primary" onClick={saveConfiguration} disabled={busy || items.length === 0}>Сохранить конфигурацию</button>
              ) : (
                <button className="primary" onClick={saveConfiguration} disabled={busy || items.length === 0}>Оформить заказ</button>
              )}
            </div>
          </div>
        </div>
      </div>

      {(check || saved) && (
        <div className="card">
          <h2>Результат проверки</h2>
          {issues.length > 0 ? (
            <div className="alert err">
              <b>Несовместимая конфигурация (422):</b>
              <ul>{issues.map((i, idx) => <li key={idx}>{i.message}</li>)}</ul>
            </div>
          ) : (
            <div className="alert ok">Конфигурация совместима</div>
          )}
          {unknown.length > 0 && (
            <details className="raw" style={{ marginTop: 8 }}>
              <summary className="muted small">
                Информация: {unknown.length} пар категорий без правила — проверьте вручную
              </summary>
              <ul className="small muted">{unknown.map((i, idx) => <li key={idx}>{i.message}</li>)}</ul>
            </details>
          )}
          {saved && (
            <div>
              <p>
                Спецификация <b>v{saved.version}</b>, статус: <b>{saved.status}</b>, правил проверено: {saved.compatibility?.checked_rules}, версия правил: {saved.rules_version}
              </p>
              <div className="row">
                {isStaff && saved.status === "DRAFT" && <button onClick={approve}>Согласовать</button>}
                {isStaff && <button className="primary" onClick={createOrder} disabled={busy}>Оформить заказ</button>}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
