"""Validation and canonicalization for plain IPv4/IPv6 DNS server addresses.

Kept in every build (including builds without the built-in server) so settings
normalisation can preserve a saved WSL DNS address without importing server-only
modules.
"""
from __future__ import annotations

import ipaddress


class DnsAddressError(ValueError):
    """The DNS address the user typed cannot be passed to WSLc."""


def canonical_dns_address(text):
    """Return a plain IPv4 or IPv6 address, or raise ``DnsAddressError``."""
    raw = (text or '').strip()
    if raw.startswith('[') and raw.endswith(']'):
        raw = raw[1:-1].strip()
    if not raw:
        raise DnsAddressError('Enter a DNS server address.')
    if '%' in raw or '/' in raw:
        raise DnsAddressError('Enter an IPv4 or IPv6 address, such as 1.1.1.1.')
    try:
        address = ipaddress.ip_address(raw)
    except ValueError:
        raise DnsAddressError('Enter an IPv4 or IPv6 address, such as 1.1.1.1.') from None
    if address.is_unspecified or address.is_multicast:
        raise DnsAddressError('Enter the address of a DNS server.')
    if isinstance(address, ipaddress.IPv6Address):
        return address.compressed
    return str(address)
