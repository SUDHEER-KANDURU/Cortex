"""Auth infrastructure — SQLAlchemy repository implementations."""

from collections.abc import Callable
from datetime import datetime, timezone
from hmac import compare_digest

from sqlalchemy import delete, select, text, update as sa_update

from cortex.auth.domain.entities import EmailVerificationToken, PasswordResetToken, User
from cortex.auth.domain.interfaces import (
    PasswordResetTokenRepository,
    UserRepository,
    VerificationTokenRepository,
)
from cortex.db import get_async_session
from cortex.schema.models import (
    ChatSessionModel,
    EmailVerificationTokenModel,
    JobModel,
    PasswordResetTokenModel,
    UserModel,
)


class SqlAlchemyUserRepository(UserRepository):
    """SQLAlchemy user repository using shared session factory."""

    async def create(self, user: User) -> User:
        async with get_async_session() as session:
            model = UserModel(
                id=user.id,
                name=user.name,
                email=user.email,
                hashed_password=user.hashed_password,
                is_active=user.is_active,
                is_verified=user.is_verified,
                organization=user.organization,
                role=user.role,
                phone=user.phone,
                date_of_birth=user.date_of_birth,
                gender=user.gender,
            )
            session.add(model)
            await session.commit()
            await session.refresh(model)
            return self._to_entity(model)

    async def get_by_id(self, user_id: str) -> User | None:
        async with get_async_session() as session:
            result = await session.execute(
                select(UserModel).where(UserModel.id == user_id)
            )
            model = result.scalar_one_or_none()
            return self._to_entity(model) if model else None

    async def get_by_email(self, email: str) -> User | None:
        async with get_async_session() as session:
            result = await session.execute(
                select(UserModel).where(UserModel.email == email)
            )
            model = result.scalar_one_or_none()
            return self._to_entity(model) if model else None

    async def update(self, user: User) -> User:
        async with get_async_session() as session:
            await session.execute(
                sa_update(UserModel)
                .where(UserModel.id == user.id)
                .values(
                    name=user.name,
                    email=user.email,
                    is_active=user.is_active,
                    is_verified=user.is_verified,
                    organization=user.organization,
                    role=user.role,
                    phone=user.phone,
                    date_of_birth=user.date_of_birth,
                    gender=user.gender,
                    updated_at=datetime.now(timezone.utc),
                )
            )
            await session.commit()
            return user

    async def set_password(self, user_id: str, password_hash: str) -> None:
        async with get_async_session() as session:
            await session.execute(sa_update(UserModel).where(UserModel.id == user_id).values(
                hashed_password=password_hash, token_version=UserModel.token_version + 1,
            ))
            await session.commit()

    async def revoke_tokens(self, user_id: str, version: int) -> None:
        async with get_async_session() as session:
            await session.execute(sa_update(UserModel).where(
                UserModel.id == user_id, UserModel.token_version == version,
            ).values(token_version=UserModel.token_version + 1))
            await session.commit()

    async def delete(self, user_id: str) -> None:
        async with get_async_session() as session:
            result = await session.execute(
                select(UserModel).where(UserModel.id == user_id)
            )
            model = result.scalar_one_or_none()
            if model:
                # Legacy databases added ownership columns without foreign keys.
                await session.execute(delete(ChatSessionModel).where(ChatSessionModel.user_id == user_id))
                await session.execute(delete(JobModel).where(JobModel.user_id == user_id))
                await session.delete(model)
                await session.commit()

    @staticmethod
    def _to_entity(model: UserModel) -> User:
        return User(
            id=model.id,
            name=model.name,
            email=model.email,
            hashed_password=model.hashed_password,
            is_active=model.is_active,
            is_verified=model.is_verified,
            organization=model.organization,
            role=model.role,
            phone=model.phone,
            date_of_birth=model.date_of_birth,
            gender=model.gender,
            token_version=model.token_version,
            created_at=model.created_at,
            updated_at=model.updated_at,
        )


async def _store_code(model) -> None:
    table = type(model)
    async with get_async_session() as session:
        await session.execute(text("BEGIN IMMEDIATE"))
        await session.execute(sa_update(table).where(
            table.user_id == model.user_id, table.used.is_(False),
        ).values(used=True))
        session.add(model)
        await session.commit()


async def _consume_code(table, user_id: str, digest: Callable[[str], str],
                        max_attempts: int, purpose: str | None = None) -> bool:
    async with get_async_session() as session:
        await session.execute(text("BEGIN IMMEDIATE"))
        statement = select(table).where(table.user_id == user_id)
        if purpose is not None:
            statement = statement.where(table.purpose == purpose)
        model = await session.scalar(statement.order_by(table.created_at.desc(), table.id.desc()).limit(1))
        if model is None:
            return False
        expires_at = model.expires_at.replace(tzinfo=timezone.utc)
        valid = (
            compare_digest(model.token, digest(model.id))
            and not model.used
            and model.attempts < max_attempts
            and expires_at > datetime.now(timezone.utc)
        )
        if not valid:
            model.attempts += 1
        model.used = model.used or valid or model.attempts >= max_attempts
        await session.commit()
        return valid


class SqlAlchemyVerificationTokenRepository(VerificationTokenRepository):
    async def create(self, token: EmailVerificationToken) -> EmailVerificationToken:
        await _store_code(EmailVerificationTokenModel(
            id=token.id, user_id=token.user_id, token=token.token, expires_at=token.expires_at,
        ))
        return token

    async def consume(self, user_id: str, digest: Callable[[str], str], max_attempts: int) -> bool:
        return await _consume_code(EmailVerificationTokenModel, user_id, digest, max_attempts)


class SqlAlchemyPasswordResetTokenRepository(PasswordResetTokenRepository):
    async def create(self, token: PasswordResetToken) -> PasswordResetToken:
        await _store_code(PasswordResetTokenModel(
            id=token.id, user_id=token.user_id, token=token.token, expires_at=token.expires_at,
            purpose=token.purpose,
        ))
        return token

    async def consume(self, user_id: str, digest: Callable[[str], str],
                      max_attempts: int, purpose: str) -> bool:
        return await _consume_code(PasswordResetTokenModel, user_id, digest, max_attempts, purpose)
