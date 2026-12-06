"""Deployment dependencies for the backend's auth imports."""

import re
from pathlib import Path

import pytest


@pytest.mark.parametrize("package", ["aiosmtplib", "email-validator"])
def test_auth_runtime_dependency_has_a_direct_pin(package: str) -> None:
    manifest = Path(__file__).resolve().parents[2] / "requirements.txt"
    pins = manifest.read_text(encoding="utf-8").splitlines()
    pattern = rf"{re.escape(package)}==[0-9][^\s;]*"
    assert any(re.fullmatch(pattern, line.strip(), re.IGNORECASE) for line in pins), (
        f"{package} must be pinned in the runtime requirements"
    )
