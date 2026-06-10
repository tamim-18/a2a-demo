"""Three-stage router: FAQ keyword → LLM peer-picker → local chitchat fallback."""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from openai import AsyncOpenAI

from copilot.discovery import AgentRegistry

log = logging.getLogger(__name__)


@dataclass
class RouteDecision:
    kind: str  # "faq" | "peer" | "chitchat"
    text: str | None = None       # for faq / chitchat — the answer text directly
    peer_url: str | None = None    # for peer — which peer to delegate to
    reason: str = ""               # human-readable trace


_FAQS: list[dict[str, Any]] = []


def load_faqs(path: str | Path) -> None:
    global _FAQS
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or []
    _FAQS = data if isinstance(data, list) else []
    log.info("loaded %d FAQ entries", len(_FAQS))


def _faq_match(user_text: str) -> dict[str, Any] | None:
    t = user_text.lower()
    for entry in _FAQS:
        for kw in entry.get("keywords", []):
            if kw.lower() in t:
                return entry
    return None


async def _llm_choose_peer(user_text: str, registry: AgentRegistry) -> tuple[str | None, str]:
    """Ask the LLM which peer (if any) should handle the message.
    Returns (peer_url_or_None, reason_text).
    """
    api_key = os.environ.get("OPENAI_API_KEY", "")
    model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
    if not api_key:
        return None, "no OPENAI_API_KEY; router falls back to chitchat"

    if not registry.peers:
        return None, "no peers discovered; router falls back to chitchat"

    summary = registry.summary_for_router()
    prompt = f"""You are the router inside a Business Copilot agent.
Given the user's message and the list of available peer agents (each with their skills),
decide which peer (if any) should handle this message.

Respond with STRICT JSON of the form:
  {{"peer_url": "<url>", "reason": "<short reason mentioning the matched skill id>"}}
OR if no peer fits (general chitchat / unclear / not in scope):
  {{"peer_url": null, "reason": "<short reason>"}}

Available peers:
{summary}

User message: {user_text}

JSON:"""

    client = AsyncOpenAI(api_key=api_key)
    resp = await client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        temperature=0,
        response_format={"type": "json_object"},
    )
    raw = resp.choices[0].message.content or "{}"
    try:
        parsed = json.loads(raw)
        url = parsed.get("peer_url")
        reason = str(parsed.get("reason", ""))
        if url and registry.by_url(url):
            return url, reason
        return None, reason or "LLM returned no peer"
    except Exception as e:
        return None, f"router JSON parse failed: {e}"


async def _llm_chitchat(user_text: str) -> str:
    api_key = os.environ.get("OPENAI_API_KEY", "")
    model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
    if not api_key:
        return "(no OPENAI_API_KEY — copilot chitchat disabled)"
    client = AsyncOpenAI(api_key=api_key)
    resp = await client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": (
                "You are the Business Copilot — friendly and concise. "
                "Keep replies under 3 sentences. If the user asks about real "
                "business data (products, sheets, etc.) and you got here, it "
                "means no peer agent matched — politely suggest examples."
            )},
            {"role": "user", "content": user_text},
        ],
        temperature=0.4,
    )
    return (resp.choices[0].message.content or "").strip()


async def route(user_text: str, registry: AgentRegistry) -> RouteDecision:
    """Run the three-stage routing."""
    # Stage 1: FAQ
    faq = _faq_match(user_text)
    if faq:
        return RouteDecision(
            kind="faq",
            text=faq["answer"].strip(),
            reason=f"FAQ matched keywords {faq.get('keywords', [])[:2]}",
        )

    # Stage 2: LLM peer-picker
    peer_url, reason = await _llm_choose_peer(user_text, registry)
    if peer_url:
        peer = registry.by_url(peer_url)
        return RouteDecision(
            kind="peer",
            peer_url=peer_url,
            reason=f"LLM chose {peer.name if peer else peer_url} -- {reason}",
        )

    # Stage 3: chitchat
    text = await _llm_chitchat(user_text)
    return RouteDecision(
        kind="chitchat",
        text=text,
        reason=f"no peer match ({reason}); local chitchat",
    )
