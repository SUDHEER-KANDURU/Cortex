"""Resolve authenticated users and client IPs for rate limiting."""

from ipaddress import IPv6Address, ip_address

from fastapi import Request

from cortex.config import get_settings


def resolve_identity(request: Request) -> str:
    """Extract the rate-limiting identity key from a request.

    Priority:
    1. Authenticated user ID (set by auth middleware/dependency via request.state)
    2. Client IP address

    Returns a string key suitable for use as a rate limiter bucket key.
    """
    # Check if auth dependency has attached a user to request state
    user_id = getattr(request.state, "user_id", None)
    if user_id:
        return f"user:{user_id}"

    # Fall back to client IP
    return f"ip:{_get_client_ip(request)}"


def resolve_ip_identity(request: Request) -> str:
    """Extract IP-only identity (for auth endpoints where no user is known yet)."""
    return f"ip:{_get_client_ip(request)}"


def _parse_ip(value: str):
    if "%" in value:
        raise ValueError("Scoped IP addresses are not valid proxy identities")
    address = ip_address(value)
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def _get_client_ip(request: Request) -> str:
    """Trust a forwarded chain only when it arrived from a configured peer."""
    if not request.client:
        return "unknown"
    peer = request.client.host
    networks = get_settings().trusted_proxy_ips
    try:
        direct_ip = _parse_ip(peer)
    except ValueError:
        return peer
    if not any(direct_ip in network for network in networks):
        return str(direct_ip)

    values = request.headers.getlist("x-forwarded-for")
    try:
        chain = [_parse_ip(entry.strip()) for value in values for entry in value.split(",")]
    except ValueError:
        return str(direct_ip)
    for address in reversed(chain):
        if not any(address in network for network in networks):
            return str(address)
    return str(direct_ip)
