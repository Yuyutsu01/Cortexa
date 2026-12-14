"""Base Service Module.

Provides transaction lifecycle management, savepoint handling, and session coordination for business logic.
"""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# Key in AsyncSession.info tracking nested transaction() blocks across services.
_UNIT_OF_WORK_DEPTH = "cortexa.unit_of_work_depth"


class BaseService:
    """Base application service managing database sessions and transaction boundaries."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[AsyncSession, None]:
        """Execute a block of operations as one atomic unit of work.

        The outermost block owns the unit of work: it commits on success and rolls
        back on failure. This holds even when earlier reads have already autobegun a
        transaction on the session — merely releasing a savepoint there would leave
        the writes uncommitted, and they would be discarded when the session closes.

        Blocks nested inside an active unit of work (including across services that
        share the session) run in a SAVEPOINT so they can fail independently.
        """
        depth = int(self.session.info.get(_UNIT_OF_WORK_DEPTH, 0))

        if depth > 0:
            self.session.info[_UNIT_OF_WORK_DEPTH] = depth + 1
            try:
                async with self.session.begin_nested():
                    yield self.session
            except Exception as exc:
                logger.debug("Nested savepoint rollback triggered: %s", exc)
                raise
            finally:
                self.session.info[_UNIT_OF_WORK_DEPTH] = depth
            return

        self.session.info[_UNIT_OF_WORK_DEPTH] = 1
        try:
            yield self.session
            await self.session.commit()
        except Exception as exc:
            logger.warning("Transaction rollback triggered: %s", exc)
            await self.session.rollback()
            raise
        finally:
            self.session.info[_UNIT_OF_WORK_DEPTH] = 0

    async def commit(self) -> None:
        """Explicitly commit pending session changes."""
        await self.session.commit()

    async def rollback(self) -> None:
        """Roll back pending session changes."""
        await self.session.rollback()
