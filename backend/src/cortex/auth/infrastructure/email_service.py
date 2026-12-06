"""Email service — sends transactional emails via SMTP (async).

Supports: email verification, password reset, password change, and a test email.
Falls back gracefully when SMTP is not configured (logs a warning, doesn't
crash the caller). Security modes:
  - starttls (default, port 587): plain TCP, then STARTTLS upgrade
  - ssl (port 465): implicit TLS from the first byte
  - none: plaintext — local Mailpit only; credentials over it trigger a warning
"""

import asyncio
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

import aiosmtplib
import structlog
from cortex.config import Settings

logger = structlog.get_logger()

#: How much of the provider's SMTP response text to keep in logs/err messages.
_MAX_RESPONSE_CHARS = 200


@dataclass(frozen=True)
class MailConfigStatus:
    """Result of evaluating SMTP readiness (used for the startup log line)."""

    configured: bool
    mode: str  # starttls | ssl | none
    host: str
    port: int
    missing: tuple[str, ...]


def _scrub(text: str, *secrets: str) -> str:
    """Remove any secret value from a provider response before logging."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    return text[:_MAX_RESPONSE_CHARS]


def resolve_security_mode(settings: Settings) -> str:
    """Map SMTP_SECURITY (or legacy SMTP_USE_TLS) to starttls | ssl | none."""
    if settings.smtp_security:
        return settings.smtp_security
    return "starttls" if settings.smtp_use_tls else "none"


def evaluate_mail_config(settings: Settings) -> MailConfigStatus:
    """Decide whether SMTP is usable and which settings are missing."""
    mode = resolve_security_mode(settings)
    missing: list[str] = []
    if not settings.smtp_host:
        missing.append("SMTP_HOST")
    if mode != "none":
        password = settings.smtp_password.get_secret_value()
        if not settings.smtp_user:
            missing.append("SMTP_USER")
        if not password:
            missing.append("SMTP_PASSWORD")
    return MailConfigStatus(
        configured=bool(settings.smtp_host) and not missing,
        mode=mode,
        host=settings.smtp_host,
        port=settings.smtp_port,
        missing=tuple(missing),
    )


def log_mail_config(settings: Settings) -> None:
    """One startup line describing the mail configuration. No secrets."""
    status = evaluate_mail_config(settings)
    if status.configured:
        logger.info(
            "smtp_configured",
            mode=status.mode,
            host=status.host,
            port=status.port,
        )
    else:
        detail = ", ".join(status.missing) if status.missing else "nothing is set"
        logger.warning(
            "smtp_not_configured",
            detail=f"emails will not be sent; missing: {detail}",
            hint="Set the SMTP values in docker/.env (Docker stack) or "
                 "backend/.env (local runs).",
        )


class EmailService:
    """Async SMTP email sender with plain-text + HTML alternative bodies."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._host = settings.smtp_host
        self._port = settings.smtp_port
        self._user = settings.smtp_user
        # SecretStr: never surfaces in repr() or accidental logs.
        self._password = settings.smtp_password
        self._from_email = settings.smtp_from_email
        self._from_name = settings.smtp_from_name
        self._security = resolve_security_mode(settings)
        self._connect_timeout = settings.smtp_connect_timeout_seconds
        self._total_timeout = settings.smtp_total_timeout_seconds
        # Populated only when a send fails; type + scrubbed provider message.
        self.last_error: dict[str, str] | None = None

    @property
    def is_configured(self) -> bool:
        """True when SMTP can be used (mode `none` needs only a host)."""
        return evaluate_mail_config(self._settings).configured

    # ── Public senders ─────────────────────────────────────────────────────

    async def send_verification_email(self, to_email: str, name: str, token: str) -> bool:
        """Send the email-verification OTP code."""
        expiry = self._settings.verification_token_expire_hours * 60
        return await self._send_otp(to_email, name, token, "verify your email address",
                                    "Your Cortex verification code", expiry)

    async def send_password_reset_email(self, to_email: str, name: str, token: str) -> bool:
        """Send the password-reset OTP code."""
        expiry = self._settings.password_reset_token_expire_hours * 60
        return await self._send_otp(to_email, name, token, "reset your password",
                                     "Your Cortex password reset code", expiry)

    async def send_password_change_email(self, to_email: str, name: str, token: str) -> bool:
        """Send the password-change authorization OTP code."""
        expiry = self._settings.password_reset_token_expire_hours * 60
        return await self._send_otp(to_email, name, token, "change your account password",
                                    "Your Cortex password change code", expiry)

    async def send_test_email(self, to_email: str) -> bool:
        """Send a minimal test message (used by backend/scripts/send_test_email.py)."""
        return await self._send(
            to_email,
            "Cortex SMTP test",
            "This is a test email from Cortex. If you can read this, SMTP works.",
            "<p>This is a test email from Cortex. If you can read this, SMTP works.</p>",
        )

    # ── Internals ───────────────────────────────────────────────────────────

    async def _send_otp(
        self, to_email: str, name: str, code: str, purpose: str,
        subject: str, expiry_minutes: int,
    ) -> bool:
        plain = self._render_otp_plain(name, code, purpose, expiry_minutes)
        html = self._render_otp_template(name, code, purpose, expiry_minutes)
        return await self._send(to_email, subject, plain, html, sensitive=(code,))

    async def _send(
        self, to_email: str, subject: str, plain_body: str, html_body: str,
        sensitive: tuple[str, ...] = (),
    ) -> bool:
        """Send one email. Returns True on success; never raises to the caller."""
        status = evaluate_mail_config(self._settings)
        if not status.configured:
            logger.warning(
                "email_not_sent_smtp_not_configured",
                to=to_email,
                subject=subject,
                missing=",".join(status.missing) or "SMTP_HOST",
                hint="Set the missing SMTP values in docker/.env (Docker stack) "
                     "or backend/.env (local runs).",
            )
            return False

        msg = self._build_message(to_email, subject, plain_body, html_body)

        password = self._password.get_secret_value()
        use_credentials = bool(self._user or password)
        if self._security == "none" and use_credentials:
            logger.warning(
                "smtp_credentials_over_insecure_connection",
                host=self._host,
                note="SMTP_SECURITY=none was set deliberately; credentials are "
                     "being sent over a plaintext connection (local testing only).",
            )

        if self._security == "ssl":
            tls_kwargs = {"use_tls": True, "start_tls": False}
        elif self._security == "starttls":
            tls_kwargs = {"use_tls": False, "start_tls": True}
        else:  # none
            tls_kwargs = {"use_tls": False, "start_tls": False}

        try:
            await asyncio.wait_for(
                aiosmtplib.send(
                    msg,
                    hostname=self._host,
                    port=self._port,
                    username=self._user or None,
                    password=password or None,
                    timeout=self._connect_timeout,
                    sender=self._from_email,
                    recipients=[to_email],
                    **tls_kwargs,  # type: ignore[arg-type]
                ),
                timeout=self._total_timeout,
            )
            self.last_error = None
            logger.info("email_sent", to=to_email, subject=subject)
            return True
        except Exception as exc:  # noqa: BLE001 — a send failure must never
            # propagate: registration, resend and password flows rely on this.
            response = getattr(exc, "message", "") or ""
            if not response:
                # SMTPResponseError-style exceptions stringify with code+text
                response = str(exc)
            response = _scrub(response, password, self._user, *sensitive)
            error_type = type(exc).__name__
            self.last_error = {"type": error_type, "message": response}
            logger.error(
                "email_send_failed",
                to=to_email,
                subject=subject,
                error_type=error_type,
                response=response,
                host=self._host,
            )
            return False

    def _build_message(
        self, to_email: str, subject: str, plain_body: str, html_body: str,
    ) -> EmailMessage:
        """Multipart/alternative with valid From, Date and Message-ID headers."""
        msg = EmailMessage()
        msg["From"] = formataddr((self._from_name, self._from_email))
        msg["To"] = to_email
        msg["Subject"] = subject
        msg["Date"] = formatdate(localtime=False)
        domain = self._from_email.rsplit("@", 1)[-1] if "@" in self._from_email else "cortex.local"
        msg["Message-ID"] = make_msgid(domain=domain)
        msg.set_content(plain_body)
        msg.add_alternative(html_body, subtype="html")
        return msg

    @staticmethod
    def _render_otp_plain(name: str, code: str, purpose: str, expiry_minutes: int) -> str:
        return (
            f"Hi {name},\n\n"
            f"Your Cortex code to {purpose} is:\n\n"
            f"    {code}\n\n"
            f"This code expires in {expiry_minutes} minutes.\n\n"
            "If you did not request this code, you can safely ignore this email.\n"
        )

    # ── HTML Email Template ─────────────────────────────────────────────────

    def _render_otp_template(
        self, name: str, otp_code: str, purpose: str, expiry_minutes: int,
    ) -> str:
        # Split OTP into individual digits for styled display
        digits_html = "".join(
            f'<td style="width:40px;height:48px;text-align:center;font-size:24px;font-weight:700;'
            f'color:#1A1814;background:#F4F2EE;border-radius:8px;border:1px solid #EDEAE6;'
            f'font-family:\'Courier New\',monospace;letter-spacing:0;">{d}</td>'
            for d in otp_code
        )

        return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,
  initial-scale=1.0"></head>
<body style="margin:0;padding:0;background:#F0EEEB;
  font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" style="padding:40px 20px;">
    <tr><td align="center">
      <table width="100%" style="max-width:480px;background:#FFFFFF;border-radius:16px;
        overflow:hidden;box-shadow:0 4px 24px rgba(0,0,0,0.08);">
        <!-- Header -->
        <tr>
          <td style="padding:32px 40px 16px;text-align:center;">
            <h1 style="margin:0;font-size:22px;font-weight:700;color:#1A1814;
              letter-spacing:-0.03em;">Cortex</h1>
          </td>
        </tr>
        <!-- Body -->
        <tr>
          <td style="padding:0 40px 32px;text-align:center;">
            <p style="margin:0 0 20px;font-size:14px;line-height:1.6;color:#6B6560;">
              Hi {name},<br><br>
              Use this code to {purpose}:
            </p>
            <!-- OTP Code Display -->
            <table cellpadding="0" cellspacing="6" style="margin:0 auto 24px;">
              <tr>
                {digits_html}
              </tr>
            </table>
            <p style="margin:0 0 12px;font-size:13px;color:#6B6560;">
              If the code tiles above do not display, your code is
              <strong style="font-family:'Courier New',monospace;">{otp_code}</strong>
            </p>
            <p style="margin:0;font-size:12px;line-height:1.5;color:#9A9590;">
              Enter this code on the Cortex verification page.<br>
              This code expires in {expiry_minutes} minutes.
            </p>
          </td>
        </tr>
        <!-- Footer -->
        <tr>
          <td style="padding:20px 40px;background:#F9F8F6;border-top:1px solid #EDEAE6;">
            <p style="margin:0;font-size:11px;color:#9A9590;text-align:center;">
              If you didn't request this code, you can safely ignore this email.
            </p>
          </td>
        </tr>
      </table>
    </td></tr>
  </table>
</body>
</html>"""

