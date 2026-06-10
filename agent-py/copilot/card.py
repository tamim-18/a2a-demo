"""Copilot's own AgentCard — so another A2A client can discover it too."""
from a2a.types import AgentCard, AgentCapabilities, AgentInterface, AgentSkill
from a2a.utils import TransportProtocol


def build_card(base_url: str) -> AgentCard:
    return AgentCard(
        name="Business Copilot",
        description=(
            "Business-facing copilot. Handles FAQs and chitchat locally; "
            "discovers peer A2A agents at startup and delegates real queries."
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
                id="copilot.chat",
                name="Business copilot chat",
                description="General-purpose business chat; routes to peer agents via A2A when appropriate.",
                tags=["copilot", "router", "chat"],
                examples=["hi", "what can you do?", "what time is it?", "list my spreadsheets", "show top selling products"],
            ),
        ],
    )
