"""Builds a Meta client for a stored connection. Only gateway/sync/lead-capture code calls this."""
from collections.abc import Callable

from app.core.config import get_settings
from app.core.crypto import decrypt_str
from app.meta.base import MetaClient
from app.models import MetaConnection

# Tests can swap this out.
_override: Callable[[str], MetaClient] | None = None


def set_client_override(factory: Callable[[str], MetaClient] | None) -> None:
    global _override
    _override = factory


def client_for_token(token: str) -> MetaClient:
    if _override is not None:
        return _override(token)
    if get_settings().meta_mode == "live":
        from app.meta.graph import GraphMetaClient

        return GraphMetaClient(token)
    from app.meta.fake import FakeMetaClient

    return FakeMetaClient(token)


def client_for_connection(conn: MetaConnection) -> MetaClient:
    if conn.status != "active":
        from app.meta.base import MetaAuthError

        raise MetaAuthError(f"Meta connection '{conn.label}' is {conn.status}; reconnect it first.")
    return client_for_token(decrypt_str(conn.token_ciphertext))
