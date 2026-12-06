"""Auth application service — orchestrates registration, login, verification, password reset."""

from __future__ import annotations

import hmac
import secrets
import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

import structlog
from jose import JWTError, jwt
import bcrypt

if TYPE_CHECKING:
    from cortex.auth.infrastructure.email_service import EmailService

from cortex.auth.domain.entities import (
    EmailVerificationToken,
    PasswordResetToken,
    TokenPair,
    User,
)
from cortex.auth.domain.interfaces import (
    PasswordResetTokenRepository,
    UserRepository,
    VerificationTokenRepository,
)
from cortex.config import Settings
from shared.exceptions import CortexError

logger = structlog.get_logger()
MAX_CODE_ATTEMPTS = 5
INVALID_CODE = "The code is invalid or expired. Request a new code if needed."


# ── Password hashing ────────────────────────────────────────────────────────


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))


# ── Custom Exceptions ────────────────────────────────────────────────────────


class AuthError(CortexError):
    """Base auth error."""


class EmailAlreadyRegisteredError(AuthError):
    def __init__(self) -> None:
        super().__init__("An account with this email already exists.")


class InvalidCredentialsError(AuthError):
    def __init__(self) -> None:
        super().__init__("Invalid email or password.")


class AccountNotVerifiedError(AuthError):
    def __init__(self) -> None:
        super().__init__("Please verify your email before logging in.")


class InvalidTokenError(AuthError):
    def __init__(self, detail: str = "Token is invalid or has expired.") -> None:
        super().__init__(detail)


class AccountDisabledError(AuthError):
    def __init__(self) -> None:
        super().__init__("This account has been disabled.")


# ── Auth Service ─────────────────────────────────────────────────────────────


class AuthService:
    def __init__(
        self,
        user_repo: UserRepository,
        verification_repo: VerificationTokenRepository,
        reset_repo: PasswordResetTokenRepository,
        settings: Settings,
        email_service: "EmailService | None" = None,
    ) -> None:
        self._users = user_repo
        self._verifications = verification_repo
        self._resets = reset_repo
        self._settings = settings
        self._email = email_service

    # ── Registration ─────────────────────────────────────────────────────

    async def register(
        self,
        name: str,
        email: str,
        password: str,
        organization: str | None = None,
        role: str | None = None,
        phone: str | None = None,
        date_of_birth: str | None = None,
        gender: str | None = None,
    ) -> tuple[User, str]:
        """Register a new user. Returns (user, verification_token)."""
        email_lower = email.lower().strip()
        existing = await self._users.get_by_email(email_lower)
        if existing:
            raise EmailAlreadyRegisteredError()

        user = User(
            id=str(uuid.uuid4()),
            name=name.strip(),
            email=email_lower,
            hashed_password=hash_password(password),
            is_active=True,
            is_verified=False,
            organization=organization.strip() if organization else None,
            role=role.strip() if role else None,
            phone=phone.strip() if phone else None,
            date_of_birth=date_of_birth.strip() if date_of_birth else None,
            gender=gender.strip() if gender else None,
        )
        user = await self._users.create(user)

        # Create verification token
        code = await self._create_verification_token(user.id)
        logger.info("user_registered", user_id=user.id, email=user.email)

        # Send verification email (non-blocking — don't fail registration if email fails)
        await self._safe_send(
            "send_verification_email",
            to_email=user.email, name=user.name, token=code,
        )

        return user, code

    # ── Login ────────────────────────────────────────────────────────────

    async def login(self, email: str, password: str) -> TokenPair:
        """Authenticate user and return JWT token pair."""
        email_lower = email.lower().strip()
        user = await self._users.get_by_email(email_lower)

        if not user or not verify_password(password, user.hashed_password):
            raise InvalidCredentialsError()

        if not user.is_active:
            raise AccountDisabledError()

        if not user.is_verified:
            raise AccountNotVerifiedError()

        tokens = self._create_token_pair(user)
        logger.info("user_logged_in", user_id=user.id)
        return tokens

    # ── Email Verification ───────────────────────────────────────────────

    async def _safe_send(self, method: str, **kwargs: object) -> None:
        """Invoke an EmailService method; a mail failure must never crash the
        auth flow (registration, resend, forgot/change-password). The email
        service already swallows SMTP errors and returns False; this guard also
        covers unexpected exceptions so account-existence leaks stay impossible.
        """
        if not self._email:
            return
        try:
            await getattr(self._email, method)(**kwargs)  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "email_service_unexpected_failure",
                method=method,
                error_type=type(exc).__name__,
            )

    async def verify_email(self, email: str, token_str: str) -> User:
        user = await self._users.get_by_email(email.lower().strip())
        if user is None or not await self._verifications.consume(
            user.id, self._digest_for(user.id, "verify", token_str), MAX_CODE_ATTEMPTS,
        ):
            raise InvalidTokenError(INVALID_CODE)
        return await self._users.update(replace(user, is_verified=True))

    async def resend_verification(self, email: str) -> str | None:
        user = await self._users.get_by_email(email.lower().strip())
        if user is None or user.is_verified or not user.is_active:
            return None
        code = await self._create_verification_token(user.id)
        await self._safe_send(
            "send_verification_email",
            to_email=user.email, name=user.name, token=code,
        )
        return code

    async def forgot_password(self, email: str) -> str | None:
        """Create a password reset token. Returns token or None if email not found."""
        email_lower = email.lower().strip()
        user = await self._users.get_by_email(email_lower)
        if not user:
            # Don't reveal if email exists — return None silently
            return None

        code = await self._create_reset_token(user.id, "reset")
        await self._safe_send(
            "send_password_reset_email",
            to_email=user.email, name=user.name, token=code,
        )
        return code

    async def reset_password(self, email: str, token_str: str, new_password: str) -> User:
        user = await self._users.get_by_email(email.lower().strip())
        if user is None:
            raise InvalidTokenError(INVALID_CODE)
        return await self._apply_password_change(user, token_str, new_password, "reset")

    # ── Token Utilities ──────────────────────────────────────────────────

    def _create_token_pair(self, user: User) -> TokenPair:
        now = datetime.now(timezone.utc)

        access_payload = {
            "sub": user.id,
            "ver": user.token_version,
            "email": user.email,
            "type": "access",
            "exp": now + timedelta(minutes=self._settings.access_token_expire_minutes),
            "iat": now,
        }
        refresh_payload = {
            "sub": user.id,
            "ver": user.token_version,
            "email": user.email,
            "type": "refresh",
            "exp": now + timedelta(days=self._settings.refresh_token_expire_days),
            "iat": now,
        }

        access_token = jwt.encode(
            access_payload, self._settings.jwt_secret, algorithm=self._settings.jwt_algorithm
        )
        refresh_token = jwt.encode(
            refresh_payload, self._settings.jwt_secret, algorithm=self._settings.jwt_algorithm
        )
        return TokenPair(access_token=access_token, refresh_token=refresh_token)

    def decode_access_token(self, token: str) -> dict:
        """Decode and validate an access token. Raises InvalidTokenError on failure."""
        try:
            payload = jwt.decode(
                token, self._settings.jwt_secret, algorithms=[self._settings.jwt_algorithm]
            )
            if payload.get("type") != "access":
                raise InvalidTokenError("Invalid token type.")
            return payload
        except JWTError:
            raise InvalidTokenError("Token is invalid or has expired.")

    async def _refresh_user(self, refresh_token_str: str) -> User:
        try:
            payload = jwt.decode(
                refresh_token_str, self._settings.jwt_secret,
                algorithms=[self._settings.jwt_algorithm],
            )
        except JWTError as error:
            raise InvalidTokenError() from error
        if payload.get("type") != "refresh" or not isinstance(payload.get("sub"), str):
            raise InvalidTokenError()
        user = await self._users.get_by_id(payload["sub"])
        if user is None or not user.is_active or payload.get("ver") != user.token_version:
            raise InvalidTokenError()
        return user

    async def refresh_tokens(self, refresh_token_str: str) -> TokenPair:
        return self._create_token_pair(await self._refresh_user(refresh_token_str))

    async def logout(self, refresh_token_str: str, user: User | None = None) -> None:
        user = user or await self._refresh_user(refresh_token_str)
        await self._users.revoke_tokens(user.id, user.token_version)

    def _digest_for(self, user_id: str, purpose: str, code: str) -> Callable[[str], str]:
        key = hmac.digest(self._settings.jwt_secret.encode(), b"cortex-auth-code-v1", "sha256")

        def digest(token_id: str) -> str:
            message = f"{purpose}:{user_id}:{token_id}:{code}".encode()
            return hmac.digest(key, message, "sha256").hex()

        return digest

    async def _create_verification_token(self, user_id: str) -> str:
        code = f"{secrets.randbelow(1_000_000):06d}"
        token_id = str(uuid.uuid4())
        await self._verifications.create(EmailVerificationToken(
            id=token_id, user_id=user_id,
            token=self._digest_for(user_id, "verify", code)(token_id),
            expires_at=datetime.now(timezone.utc)
            + timedelta(hours=self._settings.verification_token_expire_hours),
        ))
        return code

    async def _create_reset_token(self, user_id: str, purpose: str) -> str:
        code = f"{secrets.randbelow(1_000_000):06d}"
        token_id = str(uuid.uuid4())
        await self._resets.create(PasswordResetToken(
            id=token_id, user_id=user_id, purpose=purpose,
            token=self._digest_for(user_id, purpose, code)(token_id),
            expires_at=datetime.now(timezone.utc)
            + timedelta(hours=self._settings.password_reset_token_expire_hours),
        ))
        return code

    async def get_user_by_id(self, user_id: str) -> User | None:
        return await self._users.get_by_id(user_id)

    async def delete_account(self, user_id: str) -> None:
        """Permanently delete a user account from the database."""
        user = await self._users.get_by_id(user_id)
        if user is not None:
            await self._users.revoke_tokens(user.id, user.token_version)
            await self._users.delete(user_id)

    # ── Profile Update ───────────────────────────────────────────────────

    async def update_profile(
        self,
        user_id: str,
        name: str | None = None,
        organization: str | None = None,
        role: str | None = None,
        phone: str | None = None,
        date_of_birth: str | None = None,
        gender: str | None = None,
    ) -> User:
        """Update user profile fields. Only updates non-None values."""
        user = await self._users.get_by_id(user_id)
        if not user:
            raise InvalidTokenError("User not found.")

        updated_user = User(
            id=user.id,
            name=name.strip() if name else user.name,
            email=user.email,
            hashed_password=user.hashed_password,
            is_active=user.is_active,
            is_verified=user.is_verified,
            organization=organization.strip() if organization is not None else user.organization,
            role=role.strip() if role is not None else user.role,
            phone=phone.strip() if phone is not None else user.phone,
            date_of_birth=date_of_birth.strip() if date_of_birth is not None else user.date_of_birth,
            gender=gender.strip() if gender is not None else user.gender,
            created_at=user.created_at,
            updated_at=datetime.now(timezone.utc),
        )
        updated_user = await self._users.update(updated_user)
        logger.info("profile_updated", user_id=user.id)
        return updated_user

    # ── Change Password (OTP-secured) ────────────────────────────────────

    async def request_password_change(self, user_id: str) -> None:
        """Send OTP to user's email for password change authorization."""
        user = await self._users.get_by_id(user_id)
        if not user:
            raise InvalidTokenError("User not found.")

        code = await self._create_reset_token(user.id, "change")
        await self._safe_send(
            "send_password_change_email",
            to_email=user.email, name=user.name, token=code,
        )

    async def change_password(self, user_id: str, code: str, new_password: str) -> User:
        user = await self._users.get_by_id(user_id)
        if user is None:
            raise InvalidTokenError(INVALID_CODE)
        return await self._apply_password_change(user, code, new_password, "change")

    async def _apply_password_change(self, user: User, code: str, new_password: str, purpose: str) -> User:
        if not await self._resets.consume(
            user.id, self._digest_for(user.id, purpose, code), MAX_CODE_ATTEMPTS, purpose,
        ):
            raise InvalidTokenError(INVALID_CODE)
        await self._users.set_password(user.id, hash_password(new_password))
        return await self._users.get_by_id(user.id) or user
