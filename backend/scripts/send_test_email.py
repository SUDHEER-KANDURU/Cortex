"""Send one test email through the real Cortex email service.

Usage (from the backend/ directory):

    python scripts/send_test_email.py you@example.com
    or:  venv/Scripts/python.exe scripts/send_test_email.py you@example.com

Prints "sent" on success, or the error type and the provider's short SMTP
response on failure. Never prints the password or the settings object.

Docker equivalent, if you prefer to test inside the stack:

    docker compose -f docker/docker-compose.yml -f docker/docker-compose.mail.yml \
        exec api python scripts/send_test_email.py you@example.com

(The script is baked into the api image via `COPY backend/scripts ./scripts`.)
"""

import asyncio
import sys
from pathlib import Path

# Make `cortex` importable when the script is run from backend/ directly.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


async def main() -> int:
    if len(sys.argv) != 2:
        print("usage: python -m scripts.send_test_email <recipient@example.com>")
        return 2
    recipient = sys.argv[1]

    from cortex.auth.infrastructure.email_service import (
        EmailService,
        evaluate_mail_config,
    )
    from cortex.config import get_settings

    settings = get_settings()
    status = evaluate_mail_config(settings)
    if not status.configured:
        missing = ", ".join(status.missing) if status.missing else "SMTP_HOST"
        print(f"SMTP not configured (missing: {missing}). "
              "Set the values in docker/.env (Docker) or backend/.env (local).")
        return 1

    svc = EmailService(settings)
    await svc.send_test_email(recipient)

    if svc.last_error is None:
        print("sent")
        return 0
    print(f"error_type={svc.last_error['type']}")
    print(f"provider={svc.last_error['message']}")
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
