import React, { useEffect, useMemo, useState } from "react";
import { api, ApiError } from "../api";
import { getUserRoles } from "../auth";
import { CATEGORY_LABELS, Component, formatMoney, StockInfo } from "../types";

const PAGE_SIZE = 25;

export default function CatalogPage() {
  const roles = getUserRoles();
  const canEdit = roles.some((r) => ["supply", "admin"].includes(r));
  const [components, setComponents] = useState<Component[]>([]);
  const [stock, setStock] = useState<Record<string, StockInfo>>({});
  const [category, setCategory] = useState<string>("");
  const [search, setSearch] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState({ sku: "", name: "", category: "cpu", brand: "", price: "", specs: "{}" });
  const [message, setMessage] = useState<string | null>(null);
  const [limit, setLimit] = useState(PAGE_SIZE);

  async function load() {
    try {
      // Каталог может быть больше 500 позиций — грузим постранично
      const params = new URLSearchParams({ limit: "500" });
      if (category) params.set("category", category);
      if (search) params.set("search", search);
      let list = await api<Component[]>(`/api/v1/components?${params.toString()}`);
      for (let off = 500; off < 10000; off += 500) {
        const p = new URLSearchParams({ limit: "500", offset: String(off) });
        if (category) p.set("category", category);
        if (search) p.set("search", search);
        const page = await api<Component[]>(`/api/v1/components?${p.toString()}`);
        if (!page.length) break;
        list = list.concat(page);
      }
      setComponents(list);
      setError(null);
      try {
        const stockList = await api<StockInfo[]>("/api/v1/stock");
        const map: Record<string, StockInfo> = {};
        for (const s of stockList) map[s.part_id] = s;
        setStock(map);
      } catch { /* stock not readable for this role */ }
    } catch (e) {
      setError(e as ApiError);
    }
  }

  useEffect(() => {
    setLimit(PAGE_SIZE);
    load();
  }, [category, search]);

  const categories = useMemo(() => Array.from(new Set(components.map((c) => c.category))), [components]);

  async function createComponent(e: React.FormEvent) {
    e.preventDefault();
    try {
      const specs = JSON.parse(form.specs || "{}");
      await api("/api/v1/components", {
        method: "POST",
        body: { ...form, price: Math.round(parseFloat(form.price) * 100), specs },
      });
      setMessage("Компонент добавлен");
      setShowForm(false);
      setForm({ sku: "", name: "", category: "cpu", brand: "", price: "", specs: "{}" });
      load();
    } catch (err) {
      setError(err as ApiError);
    }
  }

  async function changePrice(c: Component) {
    const value = prompt(`Новая цена для ${c.name}, ₽:`, String(c.price / 100));
    if (!value) return;
    try {
      await api(`/api/v1/components/${c.id}/price`, { method: "POST", body: { price: Math.round(parseFloat(value) * 100) } });
      load();
    } catch (err) {
      setError(err as ApiError);
    }
  }

  const shown = components.slice(0, limit);

  return (
    <div>
      {error && (
        <div className="alert err">
          <b>{error.code}:</b> {error.message}
        </div>
      )}
      {message && <div className="alert ok">{message}</div>}
      <div className="card">
        <div className="row between">
          <h2 style={{ margin: 0 }}>Каталог комплектующих (AC-01)</h2>
          <div className="row">
            <select value={category} onChange={(e) => setCategory(e.target.value)}>
              <option value="">Все категории</option>
              {Object.entries(CATEGORY_LABELS).map(([k, v]) => (
                <option key={k} value={k}>{v}</option>
              ))}
            </select>
            <input placeholder="Поиск по названию/SKU" value={search} onChange={(e) => setSearch(e.target.value)} />
            {canEdit && (
              <button className="primary" onClick={() => setShowForm(!showForm)}>
                {showForm ? "Отмена" : "Добавить компонент"}
              </button>
            )}
          </div>
        </div>
        <p className="muted small" style={{ marginBottom: 0 }}>Найдено: {components.length} позиций{components.length > limit ? `, показано ${limit}` : ""}</p>

        {showForm && (
          <form className="card" style={{ marginTop: 14, background: "#f8fafd" }} onSubmit={createComponent}>
            <div className="grid cols-3">
              <label className="field">SKU<input required value={form.sku} onChange={(e) => setForm({ ...form, sku: e.target.value })} /></label>
              <label className="field">Название<input required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
              <label className="field">Категория
                <select value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}>
                  {Object.entries(CATEGORY_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select>
              </label>
              <label className="field">Бренд<input value={form.brand} onChange={(e) => setForm({ ...form, brand: e.target.value })} /></label>
              <label className="field">Цена, ₽<input required type="number" step="0.01" value={form.price} onChange={(e) => setForm({ ...form, price: e.target.value })} /></label>
              <label className="field">Характеристики (JSON)<input value={form.specs} onChange={(e) => setForm({ ...form, specs: e.target.value })} /></label>
            </div>
            <div className="row" style={{ marginTop: 10 }}>
              <button className="primary" type="submit">Сохранить</button>
            </div>
          </form>
        )}

        <div className="table-wrap" style={{ marginTop: 12 }}>
          <table>
            <thead>
              <tr>
                <th>SKU</th><th>Название</th><th>Категория</th><th>Характеристики</th>
                <th className="right">Цена</th><th>Версия цены</th><th>Остаток</th><th></th>
              </tr>
            </thead>
            <tbody>
              {shown.map((c) => (
                <tr key={c.id}>
                  <td className="mono">{c.sku}</td>
                  <td><b>{c.name}</b><div className="muted small">{c.brand}</div></td>
                  <td>{CATEGORY_LABELS[c.category] || c.category}</td>
                  <td className="small">{Object.entries(c.specs || {}).map(([k, v]) => `${k}=${Array.isArray(v) ? v.join("/") : v}`).join(", ")}</td>
                  <td className="right">{formatMoney(c.price)}</td>
                  <td>v{c.price_version}</td>
                  <td>{stock[c.id] ? `${stock[c.id].available} шт (всего ${stock[c.id].on_hand}, резерв ${stock[c.id].reserved})` : "—"}</td>
                  <td>{canEdit && <button onClick={() => changePrice(c)}>Изменить цену</button>}</td>
                </tr>
              ))}
              {components.length === 0 && (
                <tr><td colSpan={8} className="muted">Нет данных</td></tr>
              )}
            </tbody>
          </table>
        </div>
        {components.length > limit && (
          <div style={{ marginTop: 10, textAlign: "center" }}>
            <button onClick={() => setLimit(limit + PAGE_SIZE)}>Показать ещё ({components.length - limit})</button>
          </div>
        )}
      </div>
    </div>
  );
}
