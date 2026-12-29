import React, { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { completeLogin } from "../auth";

export default function CallbackPage() {
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const processed = useRef(false);

  useEffect(() => {
    if (processed.current) return;
    processed.current = true;

    completeLogin()
      .then(() => navigate("/", { replace: true }))
      .catch((e) => setError(String(e)));
  }, [navigate]);

  return (
    <div className="center-screen">
      <div className="login-box">
        {error ? (
          <div className="alert err">Ошибка входа: {error}</div>
        ) : (
          <p>Выполняется вход…</p>
        )}
      </div>
    </div>
  );
}