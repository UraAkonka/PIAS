import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { getUsername, getUserRoles } from "../auth";
import { formatMoney, SalesReport } from "../types";

const ROLE_TITLES: Record<string, string> = {
  client: "Личный кабинет клиента",
  manager: "Рабочее место менеджера продаж",
  supply: "Рабочее место снабжения и склада",
  engineer: "Рабочее место инженера-сборщика",
  management: "Панель руководства",
  admin: "Панель администратора",
};

const ROLE_HINTS: Record<string, string> = {
  client: "Оформите заявку на подбор ПК, следите за её статусом и своими заказами.",
  manager: "Ведите заявки клиентов, согласуйте конфигурации и оформляйте заказы.",
  supply: "Принимайте поставки, контролируйте остатки и резервы на складе.",
  engineer: "Выполняйте задания сборки, фиксируйте результаты тестирования ПК.",
  management: "Смотрите KPI, выручку и маржу, журнал аудита.",
  admin: "Управляйте каталогом, справочниками и доступами.",
};

const QUICK_LINKS: { to: string; title: string; desc: string; icon: string; roles: string[] }[] = [
  { to: "/configurator", title: "Подобрать ПК", desc: "Совместимость комплектующих, цена, версия спецификации", icon: "🖥️", roles: [] },
  { to: "/requests", title: "Заявки", desc: "Бюджет, назначение и предпочтения клиента", icon: "📝", roles: [] },
  { to: "/orders", title: "Заказы", desc: "Жизненный цикл заказа, резерв, выдача и сделка", icon: "🧾", roles: [] },
  { to: "/catalog", title: "Каталог", desc: "Комплектующие, цены и правила совместимости", icon: "🗂️", roles: [] },
  { to: "/warehouse", title: "Склад", desc: "Поставки, остатки и резервы", icon: "📦", roles: ["supply", "admin", "manager"] },
  { to: "/assembly", title: "Сборка и тесты", desc: "Задания сборки и протоколы тестирования", icon: "🔧", roles: ["engineer", "manager", "admin"] },
  { to: "/analytics", title: "Аналитика и KPI", desc: "Выручка, маржа, спрос, сборка и ETL", icon: "📊", roles: ["management", "admin", "manager", "supply", "engineer"] },
  { to: "/audit", title: "Журнал аудита", desc: "Действия пользователей и события системы", icon: "🛡️", roles: ["admin", "management"] },
];

export default function HomePage() {
  const roles = getUserRoles();
  const username = getUsername();
  const primary = roles.find((r) => ROLE_TITLES[r]) || "client";
  const canSales = roles.some((r) => ["manager", "admin", "management"].includes(r));
  const [sales, setSales] = useState<SalesReport | null>(null);

  useEffect(() => {
    if (canSales) {
      api<SalesReport>("/api/v1/reports/sales").then(setSales).catch(() => undefined);
    }
  }, [canSales]);

  const links = QUICK_LINKS.filter((l) => l.roles.length === 0 || l.roles.some((r) => roles.includes(r)));

  return (
    <div>
      <div className="card" style={{ background: "linear-gradient(135deg, #eef4ff 0%, #ffffff 60%)" }}>
        <h2 style={{ marginBottom: 4 }}>{ROLE_TITLES[primary] || "Добро пожаловать"}</h2>
        <p className="muted" style={{ marginTop: 0 }}>
          {username}, {ROLE_HINTS[primary] || "Добро пожаловать в ИАС сборки ПК."}
        </p>
        {canSales && sales && (
          <div className="grid cols-4" style={{ marginTop: 14 }}>
            <div className="kpi-tile"><div className="t">Выручка</div><div className="v">{formatMoney(sales.revenue)}</div></div>
            <div className="kpi-tile"><div className="t">Завершено заказов</div><div className="v">{sales.orders_completed}</div></div>
            <div className="kpi-tile"><div className="t">Подтверждено заказов</div><div className="v">{sales.orders_confirmed}</div></div>
            <div className="kpi-tile"><div className="t">Средний чек</div><div className="v">{formatMoney(sales.average_order_value)}</div></div>
          </div>
        )}
      </div>

      <h2 style={{ fontSize: 15, margin: "18px 0 10px" }}>Быстрый доступ</h2>
      <div className="grid cols-3">
        {links.map((l) => (
          <Link to={l.to} className="card" key={l.to} style={{ margin: 0, display: "block" }}>
            <div style={{ fontSize: 22 }}>{l.icon}</div>
            <h2 style={{ margin: "6px 0 4px" }}>{l.title}</h2>
            <p className="muted small" style={{ margin: 0 }}>{l.desc}</p>
          </Link>
        ))}
      </div>
    </div>
  );
}
