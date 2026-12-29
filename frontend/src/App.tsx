import React from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { Layout, RequireRole } from "./components";
import { AccessDenied } from "./access";
import LoginPage from "./pages/LoginPage";
import CallbackPage from "./pages/CallbackPage";
import HomePage from "./pages/HomePage";
import CatalogPage from "./pages/CatalogPage";
import WarehousePage from "./pages/WarehousePage";
import RequestsPage from "./pages/RequestsPage";
import ConfiguratorPage from "./pages/ConfiguratorPage";
import OrdersPage from "./pages/OrdersPage";
import AssemblyPage from "./pages/AssemblyPage";
import AnalyticsPage from "./pages/AnalyticsPage";
import AuditPage from "./pages/AuditPage";

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/auth/callback" element={<CallbackPage />} />
      <Route element={<Layout />}>
        <Route path="/" element={<HomePage />} />
        <Route path="/catalog" element={<CatalogPage />} />
        <Route
          path="/warehouse"
          element={
            <RequireRole roles={["supply", "admin", "manager"]}>
              <WarehousePage />
            </RequireRole>
          }
        />
        <Route path="/requests" element={<RequestsPage />} />
        <Route path="/configurator" element={<ConfiguratorPage />} />
        <Route path="/orders" element={<OrdersPage />} />
        <Route
          path="/assembly"
          element={
            <RequireRole roles={["engineer", "manager", "admin"]}>
              <AssemblyPage />
            </RequireRole>
          }
        />
        <Route
          path="/analytics"
          element={
            <RequireRole roles={["management", "admin", "manager", "supply", "engineer"]}>
              <AnalyticsPage />
            </RequireRole>
          }
        />
        <Route
          path="/audit"
          element={
            <RequireRole roles={["admin", "management"]}>
              <AuditPage />
            </RequireRole>
          }
        />
        <Route
          path="/denied"
          element={
            <AccessDenied
              title="Раздел недоступен"
              message="У вашей роли нет доступа к запрошенному разделу."
              hint="Выберите другую роль в левом нижнем углу (демо-режим) или обратитесь к администратору."
            />
          }
        />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
