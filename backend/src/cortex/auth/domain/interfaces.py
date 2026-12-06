"""Auth domain interfaces — abstract contracts for infrastructure."""

from abc import ABC, abstractmethod
from collections.abc import Callable
from cortex.auth.domain.entities import User, EmailVerificationToken, PasswordResetToken


class UserRepository(ABC):
    @abstractmethod
    async def create(self, user: User) -> User:
        ...

    @abstractmethod
    async def get_by_id(self, user_id: str) -> User | None:
        ...

    @abstractmethod
    async def get_by_email(self, email: str) -> User | None:
        ...

    @abstractmethod
    async def update(self, user: User) -> User:
        ...

    @abstractmethod
    async def set_password(self, user_id: str, password_hash: str) -> None:
        ...

    @abstractmethod
    async def revoke_tokens(self, user_id: str, version: int) -> None:
        ...

    @abstractmethod
    async def delete(self, user_id: str) -> None:
        ...


class VerificationTokenRepository(ABC):
    @abstractmethod
    async def create(self, token: EmailVerificationToken) -> EmailVerificationToken:
        ...

    @abstractmethod
    async def consume(
        self, user_id: str, digest: Callable[[str], str], max_attempts: int,
    ) -> bool:
        ...


class PasswordResetTokenRepository(ABC):
    @abstractmethod
    async def create(self, token: PasswordResetToken) -> PasswordResetToken:
        ...

    @abstractmethod
    async def consume(
        self, user_id: str, digest: Callable[[str], str], max_attempts: int, purpose: str,
    ) -> bool:
        ...
