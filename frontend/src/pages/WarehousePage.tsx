import React, { useEffect, useMemo, useState } from "react";
import { api, ApiError } from "../api";
import { getUserRoles } from "../auth";
import { CATEGORY_LABELS, Component, formatMoney, StockInfo, Supply } from "../types";

const PAGE_SIZE = 25;

export default function WarehousePage() {
  const roles = getUserRoles();
  const canWrite = roles.some((r) => ["supply", "admin"].includes(r));
  const [components, setComponents] = useState<Component[]>([]);
  const [supplies, setSupplies] = useState<Supply[]>([]);
  const [stock, setStock] = useState<Record<string, StockInfo>>({});
  const [error, setError] = useState<ApiError | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [form, setForm] = useState({ supplier_id: "sup-1", supplier_name: "ООО Комплект", document_no: "", part_id: "", qty: "1", unit_cost: "" });
  const [partSearch, setPartSearch] = useState("");
  const [stockSearch, setStockSearch] = useState("");
  const [stockLimit, setStockLimit] = useState(PAGE_SIZE);

  async function load() {
    try {
      let comps: Component[] = [];
      for (let off = 0; off < 10000; off += 500) {
        const page = await api<Component[]>(`/api/v1/components?limit=500&offset=${off}`);
        if (!page.length) break;
        comps = comps.concat(page);
      }
      const sups = await api<Supply[]>("/api/v1/supplies");
      setComponents(comps);
      setSupplies(sups);
      try {
        const stockList = await api<StockInfo[]>("/api/v1/stock");
        const map: Record<string, StockInfo> = {};
        for (const s of stockList) map[s.part_id] = s;
        setStock(map);
      } catch { /* ignore */ }
      setError(null);
    } catch (e) {
      setError(e as ApiError);
    }
  }

  useEffect(() => { load(); }, []);

  async function createSupply(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api("/api/v1/supplies", {
        method: "POST",
        body: {
          supplier_id: form.supplier_id,
          supplier_name: form.supplier_name,
          document_no: form.document_no,
          items: [{ part_id: form.part_id, qty: parseInt(form.qty), unit_cost: Math.round(parseFloat(form.unit_cost) * 100) }],
        },
      });
      setMessage("Поставка принята, остаток увеличен");
      load();
    } catch (e) {
      setError(e as ApiError);
    }
  }

  // Компоненты для выпадающего списка поставки — с фильтром по поиску
  const partOptions = useMemo(() => {
    const q = partSearch.trim().toLowerCase();
    const list = q ? components.filter((c) => `${c.sku} ${c.name}`.toLowerCase().includes(q)) : components;
    return list.slice(0, 100);
  }, [components, partSearch]);

  // Таблица остатков — с поиском и пагинацией
  const stockRows = useMemo(() => {
    const q = stockSearch.trim().toLowerCase();
    const list = components.filter((c) => {
      if (!q) return true;
      return `${c.sku} ${c.name} ${CATEGORY_LABELS[c.category] || c.category}`.toLowerCase().includes(q);
    });
    return list.slice(0, stockLimit);
  }, [components, stockSearch, stockLimit]);

  return (
    <div>
      {error && <div className="alert err"><b>{error.code}:</b> {error.message}</div>}
      {message && <div className="alert ok">{message}</div>}
      <div className="card">
        <h2>Приём поставки (AC-02)</h2>
        {canWrite ? (
          <form onSubmit={createSupply}>
            <div className="grid cols-3">
              <label className="field">Поставщик (ID)<input value={form.supplier_id} onChange={(e) => setForm({ ...form, supplier_id: e.target.value })} /></label>
              <label className="field">Наименование поставщика<input value={form.supplier_name} onChange={(e) => setForm({ ...form, supplier_name: e.target.value })} /></label>
              <label className="field">Документ<input value={form.document_no} onChange={(e) => setForm({ ...form, document_no: e.target.value })} /></label>
              <label className="field">Комплектующее (поиск)
                <input placeholder="Начните вводить SKU или название…" value={partSearch} onChange={(e) => setPartSearch(e.target.value)} />
                <select required value={form.part_id} onChange={(e) => setForm({ ...form, part_id: e.target.value })} style={{ marginTop: 4 }}>
                  <option value="">— выберите —</option>
                  {partOptions.map((c) => <option key={c.id} value={c.id}>{c.sku} — {c.name}</option>)}
                </select>
                {partOptions.length === 0 && <span className="small muted">Ничего не найдено</span>}
                {partOptions.length >= 100 && <span className="small muted">Показаны первые 100 — уточните поиск</span>}
              </label>
              <label className="field">Количество<input required type="number" min="1" value={form.qty} onChange={(e) => setForm({ ...form, qty: e.target.value })} /></label>
              <label className="field">Закупочная цена, ₽<input required type="number" step="0.01" value={form.unit_cost} onChange={(e) => setForm({ ...form, unit_cost: e.target.value })} /></label>
            </div>
            <div style={{ marginTop: 10 }}><button className="primary" type="submit">Принять поставку</button></div>
          </form>
        ) : (
          <p className="muted">Только роль supply/admin может принимать поставки.</p>
        )}
      </div>

      <div className="card">
        <div className="row between">
          <h2 style={{ margin: 0 }}>Остатки</h2>
          <input placeholder="Поиск по SKU/названию/категории" value={stockSearch} onChange={(e) => { setStockSearch(e.target.value); setStockLimit(PAGE_SIZE); }} style={{ maxWidth: 320 }} />
        </div>
        <div className="table-wrap" style={{ marginTop: 12 }}>
          <table>
            <thead><tr><th>SKU</th><th>Название</th><th>Категория</th><th className="right">Всего</th><th className="right">Резерв</th><th className="right">Доступно</th><th>Версия</th></tr></thead>
            <tbody>
              {stockRows.map((c) => (
                <tr key={c.id}>
                  <td className="mono">{c.sku}</td><td>{c.name}</td>
                  <td>{CATEGORY_LABELS[c.category] || c.category}</td>
                  <td className="right">{stock[c.id]?.on_hand ?? "—"}</td>
                  <td className="right">{stock[c.id]?.reserved ?? "—"}</td>
                  <td className="right"><b>{stock[c.id]?.available ?? "—"}</b></td>
                  <td>{stock[c.id]?.version ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {components.length > stockLimit && (
          <div style={{ marginTop: 10, textAlign: "center" }}>
            <button onClick={() => setStockLimit(stockLimit + PAGE_SIZE)}>Показать ещё ({components.length - stockLimit})</button>
          </div>
        )}
      </div>

      <div className="card">
        <h2>Поставки</h2>
        <div className="table-wrap">
          <table>
            <thead><tr><th>Дата</th><th>Поставщик</th><th>Документ</th><th>Позиции</th></tr></thead>
            <tbody>
              {supplies.map((s) => (
                <tr key={s.id}>
                  <td>{new Date(s.received_at).toLocaleString("ru-RU")}</td>
                  <td>{s.supplier_name || s.supplier_id}</td>
                  <td>{s.document_no || "—"}</td>
                  <td className="small">
                    {s.items.map((i) => {
                      const c = components.find((x) => x.id === i.part_id);
                      return <div key={i.part_id}>{c ? c.sku : i.part_id}: {i.qty} шт по {formatMoney(i.unit_cost)}</div>;
                    })}
                  </td>
                </tr>
              ))}
              {supplies.length === 0 && <tr><td colSpan={4} className="muted">Поставок нет</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
