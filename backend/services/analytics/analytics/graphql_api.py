"""AC-07 Аналитика: GraphQL API поверх звёздной схемы (graphql-core).

Эндпоинт: POST /graphql  (и GET /graphql?query=... для отладки)
Один GraphQL-запрос отдаёт всё, что нужно дашборду: KPI, продажи, склад,
спрос, сборку и статус ETL. Авторизация — та же, что у REST: роль из
realm_access (Keycloak) или X-Debug-User/X-Debug-Roles (демо-стенд).

Пример:
    query {
      kpi { conversionPercent averageOrderValue grossMarginPercent ... }
      sales { revenue cost grossMargin ordersCompleted byDay { dateKey revenue orders } }
      stock { onHand reserved available sku name }
      assembly { jobsTotal testedJobs passedJobs avgDurationMinutes }
    }
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from graphql import graphql
from sqlalchemy.ext.asyncio import AsyncSession

from ias_common.auth import Principal, get_principal
from ias_common.deps import get_db

from . import api as rest

graphql_router = APIRouter(tags=["analytics-graphql"])

SCHEMA_SDL = """
type Kpi {
  calculatedAt: String
  conversionPercent: Float
  averageOrderValue: Float
  grossMarginPercent: Float
  inventoryTurnover: Float
  avgAssemblyMinutes: Float
  testSuccessPercent: Float
  onTimePercent: Float
  shortagePercent: Float
  actualDataAt: String
  naReasons: String
}

type SalesDay {
  dateKey: Int
  revenue: Int
  orders: Int
  cost: Int
}

type Sales {
  revenue: Int
  cost: Int
  grossMargin: Int
  grossMarginPercent: Float
  ordersCompleted: Int
  ordersConfirmed: Int
  averageOrderValue: Float
  currency: String
  byDay: [SalesDay!]!
  actualDataAt: String
}

type StockItem {
  partId: String
  sku: String
  name: String
  onHand: Int
  reserved: Int
  available: Int
  occurredAt: String
}

type Stock {
  items: [StockItem!]!
  actualDataAt: String
}

type DemandRow {
  category: String
  positions: Int
  qty: Int
  revenue: Int
}

type PurposeRow {
  purpose: String
  count: Int
}

type Demand {
  byCategory: [DemandRow!]!
  topPurposes: [PurposeRow!]!
  actualDataAt: String
}

type Assembly {
  jobsTotal: Int
  testedJobs: Int
  passedJobs: Int
  avgDurationMinutes: Float
  testSuccessPercent: Float
  actualDataAt: String
}

type Query {
  kpi: Kpi
  sales(dateFrom: String, dateTo: String): Sales
  stock: Stock
  demand: Demand
  assembly: Assembly
}
"""

from graphql import build_schema  # noqa: E402

schema = build_schema(SCHEMA_SDL)


def _to_camel(data: dict[str, Any], mapping: dict[str, str]) -> dict[str, Any]:
    """Map snake_case report keys to GraphQL field names."""
    out: dict[str, Any] = {}
    for gql_name, src_key in mapping.items():
        if src_key in data:
            out[gql_name] = data[src_key]
    return out


async def _resolve(source: Any, info, **args) -> Any:  # noqa: ANN001
    ctx = info.context
    request: Request = ctx["request"]
    session: AsyncSession = ctx["session"]
    principal: Principal = ctx["principal"]
    field = info.field_name
    # GraphQL resolves sibling fields concurrently; one SQLAlchemy AsyncSession
    # cannot run two statements at once, so serialize access per request.
    async with ctx["lock"]:
        return await _resolve_field(field, request, session, principal, args)


async def _resolve_field(field: str, request: Request, session: AsyncSession,
                         principal: Principal, args: dict[str, Any]) -> Any:
    if field == "kpi":
        data = await rest.report_kpi(request, session, principal)
        k = data.get("kpi", {})
        return {
            "calculatedAt": data.get("calculated_at"),
            "conversionPercent": k.get("KPI-01_conversion_percent"),
            "averageOrderValue": k.get("KPI-02_average_order_value"),
            "grossMarginPercent": k.get("KPI-03_gross_margin_percent"),
            "inventoryTurnover": k.get("KPI-04_inventory_turnover"),
            "avgAssemblyMinutes": k.get("KPI-05_avg_assembly_minutes"),
            "testSuccessPercent": k.get("KPI-06_test_success_percent"),
            "onTimePercent": k.get("KPI-07_on_time_percent"),
            "shortagePercent": k.get("KPI-08_shortage_percent"),
            "actualDataAt": data.get("actual_data_at"),
            "naReasons": json.dumps(data.get("na_reasons") or {}, ensure_ascii=False),
        }

    if field == "sales":
        data = await rest.report_sales(request, args.get("dateFrom"), args.get("dateTo"), session, principal)
        return {
            "revenue": data.get("revenue"),
            "cost": data.get("cost"),
            "grossMargin": data.get("gross_margin"),
            "grossMarginPercent": data.get("gross_margin_percent"),
            "ordersCompleted": data.get("orders_completed"),
            "ordersConfirmed": data.get("orders_confirmed"),
            "averageOrderValue": data.get("average_order_value"),
            "currency": data.get("currency"),
            "byDay": [
                {"dateKey": d.get("date_key"), "revenue": d.get("revenue"),
                 "orders": d.get("orders"), "cost": d.get("cost")}
                for d in (data.get("by_day") or [])
            ],
            "actualDataAt": data.get("actual_data_at"),
        }

    if field == "stock":
        data = await rest.report_stock(request, session, principal)
        return {
            "items": [
                {"partId": i.get("part_id"), "sku": i.get("sku"), "name": i.get("name"),
                 "onHand": i.get("on_hand"), "reserved": i.get("reserved"),
                 "available": i.get("available"), "occurredAt": i.get("occurred_at")}
                for i in (data.get("items") or [])
            ],
            "actualDataAt": data.get("actual_data_at"),
        }

    if field == "demand":
        data = await rest.report_demand(request, session, principal)
        return {
            "byCategory": [
                {"category": r.get("category"), "positions": r.get("positions"),
                 "qty": r.get("qty"), "revenue": r.get("revenue")}
                for r in (data.get("by_category") or [])
            ],
            "topPurposes": [
                {"purpose": r.get("purpose"), "count": r.get("count")}
                for r in (data.get("top_purposes") or [])
            ],
            "actualDataAt": data.get("actual_data_at"),
        }

    if field == "assembly":
        data = await rest.report_assembly(request, session, principal)
        return {
            "jobsTotal": data.get("jobs_total"),
            "testedJobs": data.get("tested_jobs"),
            "passedJobs": data.get("passed_jobs"),
            "avgDurationMinutes": data.get("avg_duration_minutes"),
            "testSuccessPercent": data.get("test_success_percent"),
            "actualDataAt": data.get("actual_data_at"),
        }
    return None


_q = schema.query_type
_q.fields["kpi"].resolve = _resolve
_q.fields["sales"].resolve = _resolve
_q.fields["stock"].resolve = _resolve
_q.fields["demand"].resolve = _resolve
_q.fields["assembly"].resolve = _resolve


async def _execute(request: Request, session: AsyncSession, principal: Principal,
                   query: str | None, variables: dict | None, operation_name: str | None):
    if not query:
        return {"errors": [{"message": "query is required"}]}
    result = await graphql(
        schema,
        query,
        variable_values=variables or {},
        operation_name=operation_name,
        context_value={"request": request, "session": session, "principal": principal,
                       "lock": asyncio.Lock()},
    )
    payload: dict[str, Any] = {}
    if result.errors:
        payload["errors"] = [
            {"message": str(e.message),
             **({"locations": [{"line": l.line, "column": l.column} for l in (e.locations or [])]} if e.locations else {})}
            for e in result.errors
        ]
    if result.data is not None:
        payload["data"] = result.data
    return payload


@graphql_router.post("/graphql")
async def graphql_post(request: Request, session: AsyncSession = Depends(get_db),
                       principal: Principal = Depends(get_principal)):
    principal.require("management", "admin", "manager")
    body = await request.json()
    payload = await _execute(request, session, principal,
                             body.get("query"), body.get("variables"), body.get("operationName"))
    return JSONResponse(payload)


@graphql_router.get("/graphql")
async def graphql_get(request: Request, query: str | None = None,
                      session: AsyncSession = Depends(get_db),
                      principal: Principal = Depends(get_principal)):
    principal.require("management", "admin", "manager")
    payload = await _execute(request, session, principal, query, None, None)
    return JSONResponse(payload)
