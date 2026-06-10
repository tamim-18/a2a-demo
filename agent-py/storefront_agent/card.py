"""AgentCard for the Storefront Agent (Karbar MCP under the hood)."""
from a2a.types import AgentCard, AgentCapabilities, AgentInterface, AgentSkill
from a2a.utils import TransportProtocol


def build_card(base_url: str) -> AgentCard:
    return AgentCard(
        name="Storefront Agent",
        description=(
            "Storefront catalog operations on Karbar: search products, list categories "
            "and brands, validate coupons, get product details. Backed by the Karbar admin API."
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
                id="product.search",
                name="Search products",
                description="Search and filter products by name, category, brand. Supports sort by 'new arrival', 'best selling', 'discount'.",
                tags=["products", "search", "catalog", "karbar", "best selling"],
                examples=["show top selling products", "search for shirts", "products under category polo-shirts"],
            ),
            AgentSkill(
                id="category.list",
                name="List categories",
                description="List all product categories with pagination.",
                tags=["categories", "list", "catalog", "karbar"],
                examples=["what categories do we have", "list all categories"],
            ),
            AgentSkill(
                id="brand.list",
                name="List brands",
                description="List all active brands.",
                tags=["brands", "list", "catalog", "karbar"],
                examples=["what brands do we sell", "list all brands"],
            ),
            AgentSkill(
                id="coupon.validate",
                name="Validate coupon",
                description="Validate a coupon code and get discount details.",
                tags=["coupon", "discount", "promo", "karbar"],
                examples=["is coupon BD2026 valid?", "validate coupon SUMMER10"],
            ),
            AgentSkill(
                id="product.details",
                name="Product details",
                description="Get full details of a single product by its slug.",
                tags=["product", "details", "karbar"],
                examples=["details of product silk-saree", "show me product ramadan-led-candle"],
            ),
        ],
    )
