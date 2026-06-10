"""Warm dssgraph-server's Redis cache for the Google Sheets connector.

The MCP server's `_get_credentials` reads `connector_id` and looks up the token
in Redis (`get_access_token_by_cid`). The cache is normally populated by
dssgraph-server's autotask agent at boot via `_resolve_headers`. From an
external A2A demo we don't go through that path, so the cache is cold.

We trigger warming by calling dssgraph-server's existing playground autotask
endpoint with a connector reference in the headers. That endpoint runs
`_resolve_headers` which calls `token_store.get_access_token(uid, bid, cid)`,
which populates Redis with `{access_token, expires_at, uid, bid}`. After
that, subsequent `get_access_token_by_cid` calls from any A2A subagent work.

No modification to dssgraph-server is required.
"""
from __future__ import annotations

import logging
import os
import uuid

import httpx

log = logging.getLogger(__name__)


async def warm_google_sheets_cache() -> bool:
    """Returns True if warming succeeded or was already warm. False on error."""
    base = os.environ.get("DSSGRAPH_BASE", "http://localhost:8080")
    cid = os.environ.get("GS_CONNECTOR_ID", "")
    uid = os.environ.get("GS_USER_ID", "")
    bid = os.environ.get("GS_BUSINESS_ID", "")

    if not (cid and uid and bid):
        log.warning("warm_google_sheets_cache: GS_CONNECTOR_ID / GS_USER_ID / "
                    "GS_BUSINESS_ID not all set; skipping warm-up")
        return False

    body = {
        "ids": {
            "userId": uid,
            "businessId": bid,
            "agentId": f"a2a-warmup-{uuid.uuid4().hex[:8]}",
            "threadId": f"a2a-warmup-{uuid.uuid4().hex[:8]}",
        },
        # Trivial message — we only need _resolve_headers to fire.
        "message": "hello",
        "mcp_config": {
            "google_sheets": {
                "url": f"{base}/google_sheets/mcp",
                "transport": "streamable_http",
                "headers": {
                    "access_token": {
                        "connector_id": cid,
                        "field": "connector.auth.token.access_token",
                    }
                },
            }
        },
        "llm_config": {"model": "gpt-4o-mini", "model_provider": "openai"},
    }

    url = f"{base}/agent/playground/autotask/chat"
    try:
        async with httpx.AsyncClient(timeout=60.0) as http:
            r = await http.post(url, json=body)
            # Even if the LLM turn errors, _resolve_headers has fired by the
            # time we get any response. So either 200 or a 500 with body is fine.
            log.info("warm_google_sheets_cache: HTTP %s", r.status_code)
            return r.status_code < 500 or "resolve" in r.text.lower()
    except Exception as e:
        log.warning("warm_google_sheets_cache failed: %s", e)
        return False
