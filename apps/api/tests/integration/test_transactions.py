"""Integration Tests for Transaction Lifecycle and Rollback Behavior."""

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.models.user import User
from app.repositories.organization_repository import OrganizationRepository
from app.repositories.user_repository import UserRepository
from app.schemas.auth import RegisterRequest
from app.schemas.organization import OrgCreate
from app.services.organization_service import OrganizationService
from app.services.user_service import UserService


@pytest.mark.asyncio
async def test_organization_creation_atomic_rollback_on_failure(
    db_session: AsyncSession,
    test_user: User,
) -> None:
    """Verify that if a subsequent step in create_organization fails, the entire transaction rolls back."""
    org_service = OrganizationService(db_session)
    org_repo = OrganizationRepository(db_session)

    # Monkeypatch membership creation to simulate unexpected failure
    async def broken_membership_create(*args, **kwargs):
        raise RuntimeError("Database constraint or network crash during membership creation")

    org_service.membership_repo.create = broken_membership_create  # type: ignore[assignment]

    with pytest.raises(RuntimeError):
        await org_service.create_organization(
            creator_user_id=test_user.id,
            request=OrgCreate(name="Failing Org", slug="failing-org"),
        )

    # Verify that the organization was rolled back and NOT persisted in the database
    persisted_org = await org_repo.get_by_slug("failing-org")
    assert persisted_org is None


@pytest.mark.asyncio
async def test_service_transaction_commits_after_prior_reads(test_engine: AsyncEngine) -> None:
    """A unit of work must commit even when a read already autobegan the transaction.

    register_user() reads (email uniqueness) before writing. That read autobegins a
    transaction, so transaction() must still commit it rather than only releasing a
    savepoint, otherwise every write is silently rolled back when the request's
    session closes (as happened on PostgreSQL).
    """
    factory = async_sessionmaker(bind=test_engine, expire_on_commit=False)

    async with factory() as session:
        await UserService(session).register_user(
            RegisterRequest(email="persist@cortexa.ai", password="SecurePassword123!")
        )
        assert not session.in_transaction(), "service left an uncommitted transaction open"

    async with factory() as fresh_session:
        persisted = await UserRepository(fresh_session).get_by_email("persist@cortexa.ai")
        assert persisted is not None
