"""YAML → A2A AgentCard parser.

Takes one agent YAML document (the project's agent schema — see
`temp/reports_agent.yaml` for the canonical shape) and a face id, and emits
exactly one `a2a.types.AgentCard` for that face.

Design notes (from the research pass — see commit message / chat):
  • Thin mapper, no intermediate IR. YAML → AgentCard directly.
  • One YAML doc → N faces → one card per call. Caller picks the face.
  • Skills are EXPLICITLY listed in YAML via each MCP server's `tools[]`.
    No live MCP `tools/list` introspection. YAML is the source of truth.
  • `face.restricted_mcp_servers` filters out whole servers (deny-list).
  • Optional `face.a2a.skill_examples[tool_name] = [...]` overrides examples.

The parser takes a Python dict (already-loaded YAML) so the source can be a
file in dev or a Firestore document in prod with no code change.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill
from a2a.utils import TransportProtocol


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def build_card_from_yaml_dict(
    doc: dict[str, Any],
    *,
    face_id: str = "business",
    base_url: str = "",
) -> AgentCard:
    """Build an A2A AgentCard for `face_id` from an already-loaded YAML dict.

    Args:
        doc: The parsed YAML document (one agent definition).
        face_id: Which face to materialize. Default "business" because the
                 Copilot in this demo is business-only.
        base_url: Public URL where this face will be served, e.g.
                  "http://localhost:9000/reports_agent/business". A trailing
                  slash is added if missing — A2A's JSON-RPC routing is
                  picky about it.

    Returns:
        AgentCard ready to serve at `{base_url}/.well-known/agent-card.json`.

    Raises:
        ValueError if `face_id` is not declared under `faces:` in the doc.
    """
    agent = doc.get("agent") or {}
    faces = doc.get("faces") or []
    mcp_servers = doc.get("mcp_servers") or []

    face = _find_face(faces, face_id)
    a2a_block = face.get("a2a") or {}

    skills = _build_skills(
        mcp_servers=mcp_servers,
        restricted=face.get("restricted_mcp_servers") or [],
        skill_examples=a2a_block.get("skill_examples") or {},
    )

    return AgentCard(
        name=f"{agent.get('name', 'Unnamed Agent')} ({face_id})",
        description=a2a_block.get("description") or agent.get("description") or "",
        version=str(agent.get("version", "1.0.0")),
        supported_interfaces=[
            AgentInterface(
                url=_with_slash(base_url),
                protocol_binding=TransportProtocol.JSONRPC.value,
                protocol_version="1.0",
            ),
        ],
        capabilities=AgentCapabilities(streaming=True),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        skills=skills,
    )


def build_card_from_yaml_file(
    path: str | Path,
    *,
    face_id: str = "business",
    base_url: str = "",
) -> AgentCard:
    """Convenience wrapper: load YAML from disk and build the card."""
    with open(path, "r", encoding="utf-8") as f:
        doc = yaml.safe_load(_strip_opt_tags(f.read()))
    return build_card_from_yaml_dict(doc, face_id=face_id, base_url=base_url)


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------

def _find_face(faces: list[dict], face_id: str) -> dict:
    for f in faces:
        if f.get("id") == face_id:
            return f
    declared = [f.get("id") for f in faces]
    raise ValueError(f"face '{face_id}' not in faces: {declared}")


def _build_skills(
    *,
    mcp_servers: list[dict],
    restricted: list[str],
    skill_examples: dict[str, list[str]],
) -> list[AgentSkill]:
    """Project MCP tools into AgentSkill list, after applying face restrictions."""
    restricted_lc = {r.lower() for r in restricted}
    skills: list[AgentSkill] = []

    for server in mcp_servers:
        server_name = server.get("name", "")
        if server_name.lower() in restricted_lc:
            continue

        for tool in server.get("tools") or []:
            # YAML tools[] may be `["foo", "bar"]` or `[{name, description}, ...]`.
            if isinstance(tool, str):
                tool_name, tool_desc = tool, ""
            else:
                tool_name = tool.get("name", "")
                tool_desc = tool.get("description", "")
            if not tool_name:
                continue

            skills.append(AgentSkill(
                id=f"{server_name.lower()}.{tool_name}",
                name=_humanize(tool_name),
                description=tool_desc or _humanize(tool_name),
                tags=[server_name],
                examples=list(skill_examples.get(tool_name, [])),
            ))

    return skills


def _humanize(snake: str) -> str:
    """`list_spreadsheets` → `List Spreadsheets`."""
    return " ".join(p.capitalize() for p in snake.replace("-", "_").split("_") if p)


def _with_slash(url: str) -> str:
    return url if url.endswith("/") else url + "/"


def _strip_opt_tags(text: str) -> str:
    """Drop the project's `!opt` YAML tag — safe_load doesn't know it.

    `!opt` means "optional" in the agent schema; treat the value as a plain
    string for parsing purposes.
    """
    return text.replace("!opt ", "")
