"""Shared Meta Graph API helpers (Facebook + Instagram)."""

from __future__ import annotations

from typing import Any

GRAPH_URL = "https://graph.facebook.com"


class MetaAPIError(RuntimeError):
    pass


def graph_get(path: str, token: str, version: str, params: dict | None = None, client: Any = None) -> dict:
    """GET /{version}/{path}; raises MetaAPIError with Meta's own message on failure."""
    import httpx

    if not token:
        raise MetaAPIError("Brak META_ACCESS_TOKEN w .env.")
    http = client or httpx.Client(timeout=30)
    try:
        resp = http.get(f"{GRAPH_URL}/{version}/{path}", params={**(params or {}), "access_token": token})
    except httpx.HTTPError as e:
        raise MetaAPIError(f"Brak połączenia z Graph API: {e}") from e
    finally:
        if client is None:
            http.close()
    data = resp.json() if resp.content else {}
    if resp.status_code >= 400 or "error" in data:
        msg = (data.get("error") or {}).get("message") or resp.text[:200]
        raise MetaAPIError(f"Graph API ({resp.status_code}): {msg}")
    return data
