"""Shared HTTPS settings and sanitized provider errors."""
from functools import lru_cache
import ssl
import sys

MAX_TOKENS = 4096


class ProviderError(Exception):
    """Only safe error codes and numeric usage may cross the provider boundary."""

    def __init__(self, code: str, *, usage: dict | None = None):
        super().__init__(code)
        self.usage = usage or {}


@lru_cache(maxsize=1)
def tls_context():
    context = ssl.create_default_context()
    if sys.platform == "darwin" and not context.cert_store_stats()["x509_ca"]:
        context.load_verify_locations(cafile="/etc/ssl/cert.pem")
    return context
