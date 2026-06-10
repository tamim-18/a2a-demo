"""Peer discovery: read peers.yaml → fetch each /.well-known/agent-card.json → build registry."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import yaml
from a2a.client import A2ACardResolver
from a2a.types import AgentCard

log = logging.getLogger(__name__)


@dataclass
class Peer:
    url: str
    name: str
    description: str
    skills: list[dict[str, Any]] = field(default_factory=list)
    card: AgentCard | None = None  # raw card for the client


class AgentRegistry:
    """In-memory registry of discovered peer agents."""

    def __init__(self) -> None:
        self.peers: list[Peer] = []

    async def discover(self, urls: list[str], timeout: float = 8.0) -> None:
        self.peers = []
        async with httpx.AsyncClient(timeout=timeout) as http:
            for url in urls:
                try:
                    resolver = A2ACardResolver(httpx_client=http, base_url=url)
                    card = await resolver.get_agent_card()
                    self.peers.append(Peer(
                        url=url,
                        name=card.name,
                        description=card.description,
                        skills=[
                            {
                                "id": s.id,
                                "name": s.name,
                                "description": s.description,
                                "tags": list(s.tags),
                                "examples": list(s.examples),
                            }
                            for s in card.skills
                        ],
                        card=card,
                    ))
                    log.info("discovered %s at %s (%d skills)", card.name, url, len(card.skills))
                except Exception as e:
                    log.warning("discovery failed for %s: %s", url, e)

    def summary_for_router(self) -> str:
        """Compact text representation for the LLM router prompt."""
        if not self.peers:
            return "(no peers discovered)"
        lines = []
        for p in self.peers:
            lines.append(f"- URL: {p.url}")
            lines.append(f"  Name: {p.name}")
            lines.append(f"  Description: {p.description}")
            for s in p.skills:
                ex = ", ".join(s["examples"][:3])
                lines.append(f"  Skill {s['id']}: {s['description']} (e.g. {ex})")
        return "\n".join(lines)

    def by_url(self, url: str) -> Peer | None:
        for p in self.peers:
            if p.url == url:
                return p
        return None

    def for_browser(self) -> list[dict[str, Any]]:
        return [
            {"url": p.url, "name": p.name, "description": p.description, "skills": p.skills}
            for p in self.peers
        ]


def load_peers_urls(path: str | Path) -> list[str]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return list(data.get("peers", []))
