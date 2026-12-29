from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class JobOut(BaseModel):
    job_id: str
    order_id: str
    order_number: str
    status: str
    items: list[dict] = Field(default_factory=list)
    engineer_id: str | None = None
    started_at: datetime | None = None
    testing_at: datetime | None = None
    completed_at: datetime | None = None
    last_test_passed: bool | None = None
    last_test_summary: str | None = None
    test_attempts: int = 0
    created_at: datetime | None = None


class TestCaseIn(BaseModel):
    name: str
    passed: bool
    details: str = ""


class TestReportIn(BaseModel):
    passed: bool | None = None  # final verdict; if omitted derived from all test cases
    tests: list[TestCaseIn] = Field(default_factory=list)
    summary: str = ""
    final: bool = True


class TestProtocolOut(BaseModel):
    protocol_id: str
    job_id: str
    order_id: str
    passed: bool
    tests: list[dict]
    summary: str
    tested_by: str | None = None
    tested_at: datetime
    is_final: bool
