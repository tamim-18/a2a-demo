"""AgentCard for the Time Agent.

A2A Agent Cards are advertised at `/.well-known/agent-card.json`.
Other agents (the copilot) discover this agent by fetching the card and
reading its `skills` list.
"""
from a2a.types import AgentCard, AgentCapabilities, AgentInterface, AgentSkill
from a2a.utils import TransportProtocol


def build_card(base_url: str) -> AgentCard:
    """Build the Time Agent's card. `base_url` is the URL at which this
    agent is mounted (e.g. http://localhost:9000/time)."""
    return AgentCard(
        name="Time Agent",
        description=(
            "Tells the current time and today's date. Pure Python — "
            "no LLM, no external tools. Demonstrates that any HTTP service "
            "with an A2A card can be a discoverable peer."
        ),
        version="0.1.0",
        supported_interfaces=[
            AgentInterface(
                url=base_url.rstrip("/") + "/",
                protocol_binding=TransportProtocol.JSONRPC.value,
                protocol_version="1.0",
            ),
        ],
        capabilities=AgentCapabilities(streaming=True),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        skills=[
            AgentSkill(
                id="time.now",
                name="Current time",
                description="Returns the current time in ISO 8601 format.",
                tags=["time", "clock", "now"],
                examples=["what time is it?", "current time", "now"],
            ),
            AgentSkill(
                id="date.today",
                name="Today's date",
                description="Returns today's date in YYYY-MM-DD format.",
                tags=["date", "today", "calendar"],
                examples=["what is today's date?", "today", "what day is it"],
            ),
        ],
    )
