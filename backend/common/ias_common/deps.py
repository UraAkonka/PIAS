from __future__ import annotations

from typing import AsyncIterator

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

# Session factory injected by the application (make_app) so that all services
# share one pattern: yield a session, commit on success, roll back on error.
# A per-app factory is preferred: get_db reads request.app.state.ias.session_factory
# when available, falling back to the module-level default set by make_app.
_SESSION_FACTORY = None


def set_session_factory(factory) -> None:
    global _SESSION_FACTORY
    _SESSION_FACTORY = factory


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    ias = getattr(request.app.state, "ias", None)
    factory = getattr(ias, "session_factory", None) if ias is not None else None
    factory = factory or _SESSION_FACTORY
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
