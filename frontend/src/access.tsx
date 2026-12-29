import React from "react";
import { Link } from "react-router-dom";

/**
 * Страница «Доступ ограничен» — показывается вместо раздела, когда у роли
 * пользователя нет прав. Вместо технической ошибки API показываем понятное
 * сообщение и подсказку, что доступно.
 */
export function AccessDenied({
  title = "Раздел недоступен",
  message = "У вашей роли нет доступа к этому разделу.",
  hint,
}: {
  title?: string;
  message?: string;
  hint?: string;
}) {
  return (
    <div className="card access-denied">
      <div className="access-icon">🔒</div>
      <h2>{title}</h2>
      <p className="muted">{message}</p>
      {hint && <p className="small muted">{hint}</p>}
      <div className="row" style={{ justifyContent: "center", marginTop: 14 }}>
        <Link to="/" className="btn primary">На главную</Link>
        <Link to="/catalog" className="btn">В каталог</Link>
      </div>
    </div>
  );
}

/** Проверка: есть ли у пользователя хотя бы одна из ролей. */
export function hasAnyRole(userRoles: string[], allowed: string[]): boolean {
  return allowed.some((r) => userRoles.includes(r));
}
