"""AC-06 РЎР±РѕСЂРєР° API: assembly jobs, stages, test protocols (A3.3вЂ“A3.5).

- OrderConfirmed event -> exactly ONE job per order (T-04, unique order_id).
- Engineer starts the job (started_at), submits tests (POST /jobs/{id}/tests).
- Final test protocol: passed -> job DONE and AssemblyCompleted(passed=true);
  failed -> job FAILED / rework allowed, AssemblyCompleted is NOT published as passed,
  so the order never becomes READY (T-05).
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ias_common.audit import audit_action
from ias_common.auth import (
    Principal, ROLE_ADMIN, ROLE_CLIENT, ROLE_ENGINEER, ROLE_MANAGER, get_principal,
)
from ias_common.deps import get_db
from ias_common.errors import Conflict, NotFound, Unprocessable
from ias_common.events import EVENT_ASSEMBLY_COMPLETED, EVENT_ASSEMBLY_STARTED
from ias_common.outbox import add_outbox, record_inbox

from .models import AssemblyJob, TestProtocol
from .schemas import JobOut, TestProtocolOut, TestReportIn

logger = logging.getLogger("assembly")
SERVICE = "assembly"

api_router = APIRouter(tags=["assembly"])





def _job_out(j: AssemblyJob) -> JobOut:
    return JobOut(job_id=str(j.id), order_id=j.order_id, order_number=j.order_number, status=j.status,
                  items=j.items or [], engineer_id=j.engineer_id, started_at=j.started_at,
                  testing_at=j.testing_at, completed_at=j.completed_at,
                  last_test_passed=j.last_test_passed, last_test_summary=j.last_test_summary,
                  test_attempts=j.test_attempts, created_at=j.created_at)


def _protocol_out(p: TestProtocol) -> TestProtocolOut:
    return TestProtocolOut(protocol_id=str(p.id), job_id=p.job_id, order_id=p.order_id,
                           passed=p.passed, tests=p.tests or [], summary=p.summary,
                           tested_by=p.tested_by, tested_at=p.tested_at, is_final=p.is_final)


async def _get_job(session: AsyncSession, job_id: str) -> AssemblyJob:
    try:
        jid = uuid.UUID(job_id)
    except ValueError:
        raise NotFound("JOB_NOT_FOUND", "Assembly job not found")
    job = await session.get(AssemblyJob, jid)
    if job is None:
        raise NotFound("JOB_NOT_FOUND", "Assembly job not found")
    return job


@api_router.get("/jobs", response_model=list[JobOut])
async def list_jobs(status: str | None = None, session: AsyncSession = Depends(get_db),
                    principal: Principal = Depends(get_principal)):
    principal.require(ROLE_ENGINEER, ROLE_MANAGER, ROLE_ADMIN)
    stmt = select(AssemblyJob).order_by(AssemblyJob.created_at.desc())
    if status:
        stmt = stmt.where(AssemblyJob.status == status)
    rows = (await session.execute(stmt)).scalars().all()
    return [_job_out(j) for j in rows]


@api_router.get("/jobs/{job_id}", response_model=JobOut)
async def get_job(job_id: str, session: AsyncSession = Depends(get_db),
                  principal: Principal = Depends(get_principal)):
    principal.require(ROLE_ENGINEER, ROLE_MANAGER, ROLE_ADMIN)
    return _job_out(await _get_job(session, job_id))


@api_router.post("/jobs/{job_id}/start", response_model=JobOut)
async def start_job(job_id: str, request: Request, session: AsyncSession = Depends(get_db),
                    principal: Principal = Depends(get_principal)):
    """Engineer takes the job: PENDING -> IN_PROGRESS, records started_at (KPI-05)."""
    principal.require(ROLE_ENGINEER, ROLE_ADMIN)
    job = await _get_job(session, job_id)
    if job.status in ("DONE",):
        raise Conflict("JOB_DONE", "Job is already done")
    if job.status == "PENDING":
        job.status = "IN_PROGRESS"
    job.engineer_id = principal.subject
    if job.started_at is None:
        job.started_at = datetime.now(timezone.utc)
    audit_action(session, service=SERVICE, actor_id=principal.subject, actor_roles=sorted(principal.roles),
                 action="job.start", resource_type="assembly_job", resource_id=str(job.id),
                 correlation_id=request.state.correlation_id)
    return _job_out(job)


@api_router.post("/jobs/{job_id}/tests", response_model=TestProtocolOut, status_code=201)
async def submit_tests(job_id: str, body: TestReportIn, request: Request,
                       session: AsyncSession = Depends(get_db),
                       principal: Principal = Depends(get_principal)):
    """Record a test protocol. A final passing protocol completes the job and publishes
    AssemblyCompleted(passed=true); a failing protocol never allows READY (T-05)."""
    principal.require(ROLE_ENGINEER, ROLE_ADMIN)
    job = await _get_job(session, job_id)
    if job.status == "DONE":
        raise Conflict("JOB_DONE", "Job is already completed")
    if not body.tests and body.passed is None:
        raise Unprocessable("EMPTY_PROTOCOL", "Provide tests or a final verdict")
    if body.tests:
        derived = all(t.passed for t in body.tests)
    else:
        derived = bool(body.passed)
    passed = derived if body.passed is None else bool(body.passed)
    now = datetime.now(timezone.utc)
    if job.started_at is None:
        job.started_at = now
    job.engineer_id = principal.subject
    job.test_attempts += 1
    job.last_test_passed = passed
    job.last_test_summary = body.summary or ("OK" if passed else "FAILED")
    job.testing_at = now
    is_final = body.final
    protocol = TestProtocol(job_id=str(job.id), order_id=job.order_id, passed=passed,
                            tests=[t.model_dump() for t in body.tests], summary=body.summary,
                            tested_by=principal.subject, tested_at=now, is_final=is_final)
    session.add(protocol)
    if is_final:
        if passed:
            job.status = "DONE"
            job.completed_at = now
        else:
            job.status = "FAILED"
        await session.flush()
        # Both pass and fail are published: AC-05 only sets READY when passed=true
        add_outbox(
            session, event_type=EVENT_ASSEMBLY_COMPLETED, aggregate_id=str(job.id),
            aggregate_version=max(1, job.test_attempts), producer=SERVICE,
            correlation_id=request.state.correlation_id,
            payload={
                "job_id": str(job.id), "order_id": job.order_id, "order_number": job.order_number,
                "passed": passed, "summary": job.last_test_summary,
                "started_at": job.started_at.isoformat() if job.started_at else None,
                "completed_at": job.completed_at.isoformat() if job.completed_at else None,
                "duration_minutes": (
                    (job.completed_at - job.started_at).total_seconds() / 60.0
                    if job.started_at and job.completed_at else None
                ),
                "tests": [t.model_dump() for t in body.tests],
            },
        )
        audit_action(session, service=SERVICE, actor_id=principal.subject,
                     actor_roles=sorted(principal.roles), action="job.tests_final",
                     resource_type="assembly_job", resource_id=str(job.id),
                     correlation_id=request.state.correlation_id,
                     details={"passed": passed, "attempt": job.test_attempts})
    else:
        job.status = "IN_PROGRESS"
        audit_action(session, service=SERVICE, actor_id=principal.subject,
                     actor_roles=sorted(principal.roles), action="job.tests_intermediate",
                     resource_type="assembly_job", resource_id=str(job.id),
                     correlation_id=request.state.correlation_id, details={"passed": passed})
    return _protocol_out(protocol)


@api_router.get("/jobs/{job_id}/tests", response_model=list[TestProtocolOut])
async def list_protocols(job_id: str, session: AsyncSession = Depends(get_db),
                         principal: Principal = Depends(get_principal)):
    principal.require(ROLE_ENGINEER, ROLE_MANAGER, ROLE_ADMIN)
    job = await _get_job(session, job_id)
    rows = (await session.execute(
        select(TestProtocol).where(TestProtocol.job_id == str(job.id)).order_by(TestProtocol.tested_at)
    )).scalars().all()
    return [_protocol_out(p) for p in rows]


# ---------------------- Event consumer: OrderConfirmed -----------------------

async def handle_order_confirmed(settings, envelope: dict[str, Any]) -> None:
    """AC-05 -> AC-06: create exactly one assembly job per order (idempotent, T-04)."""
    from ias_common.db_session import create_engine, create_session_factory

    payload = envelope.get("payload") or {}
    order_id = payload.get("order_id")
    if not order_id:
        return
    engine = create_engine(settings)
    factory = create_session_factory(engine)
    try:
        async with factory() as s:
            try:
                if not await record_inbox(
                    s, event_id=envelope["event_id"], event_type=envelope.get("type", "OrderConfirmed"),
                    aggregate_id=str(order_id), aggregate_version=int(envelope.get("version", 1)),
                    consumer=SERVICE,
                ):
                    await s.commit()
                    return
                existing = (await s.execute(
                    select(AssemblyJob).where(AssemblyJob.order_id == str(order_id))
                )).scalar_one_or_none()
                if existing is None:
                    job = AssemblyJob(
                        order_id=str(order_id), order_number=payload.get("number", ""),
                        status="PENDING", items=payload.get("items") or [],
                        correlation_id=envelope.get("correlation_id"),
                    )
                    s.add(job)
                    try:
                        await s.flush()
                    except IntegrityError:
                        await s.rollback()
                        return
                await s.commit()
            except Exception:
                await s.rollback()
                raise
    finally:
        await engine.dispose()



async def handle_order_cancelled(settings, envelope: dict[str, Any]) -> None:
    """Заказ отменён -> задание сборки удаляется из «Сборка и тесты»."""
    from ias_common.db_session import create_engine, create_session_factory

    payload = envelope.get("payload") or {}
    order_id = payload.get("order_id") or envelope.get("aggregate_id")
    if not order_id:
        return
    engine = create_engine(settings)
    factory = create_session_factory(engine)
    try:
        async with factory() as s:
            try:
                if not await record_inbox(
                    s, event_id=envelope["event_id"], event_type=envelope.get("type", "OrderCancelled"),
                    aggregate_id=str(order_id), aggregate_version=int(envelope.get("version", 1)),
                    consumer=SERVICE,
                ):
                    await s.commit()
                    return
                jobs = (await s.execute(
                    select(AssemblyJob).where(AssemblyJob.order_id == str(order_id))
                )).scalars().all()
                for job in jobs:
                    await s.delete(job)
                await s.commit()
            except Exception:
                await s.rollback()
                raise
    finally:
        await engine.dispose()