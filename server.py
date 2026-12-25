"""Seller Margin MCP Server — dual-transport (stdio + Streamable HTTP) entrypoint."""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import os
import sys
from collections.abc import AsyncIterator
from typing import Any

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from auth import (
    MCPAuthRateLimitMiddleware,
    handle_creem_webhook_event,
    verify_creem_signature,
)
from db import init_db
from modules.margin import (
    calc_platform_margin,
    compare_platform_margins,
    load_fee_rates,
)

load_dotenv()

# Configure logging strictly to stderr (never stdout, which breaks stdio MCP transport)
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger("seller_margin.server")

# Initialize SQLite / JSON fallback store on import
init_db()

mcp = MCPServer(
    name="seller-margin-mcp",
    title="Seller Margin MCP",
    description=(
        "Cross-platform e-commerce profit margin, fee, refund shrinkage, and "
        "break-even ROAS calculator for Amazon FBA, Amazon FBM, TikTok Shop, and Shopify."
    ),
    version="0.1.0",
)


@mcp.tool(
    name="calc_platform_margin",
    description=(
        "Calculate true net profit, margin %, refund shrinkage estimate, break-even price, "
        "and break-even ROAS for amazon_fba, amazon_fbm, tiktok_shop, or shopify across US/UK/EU/CA."
    ),
)
def tool_calc_platform_margin(
    platform: str,
    price: float,
    cost: float,
    shipping_cost: float,
    ad_spend: float = 0.0,
    region: str = "US",
) -> dict[str, Any]:
    """Calculate true net margin, platform fees, refund loss estimate, break-even price, and break-even ROAS."""
    return calc_platform_margin(
        platform=platform,
        price=price,
        cost=cost,
        shipping_cost=shipping_cost,
        ad_spend=ad_spend,
        region=region,
    )


@mcp.tool(
    name="compare_platform_margins",
    description=(
        "Compare true net profit, net margin %, break-even price, and break-even ROAS for the same "
        "product across Amazon FBA, Amazon FBM, TikTok Shop, and Shopify, returning a Markdown comparison table."
    ),
)
def tool_compare_platform_margins(
    price: float,
    cost: float,
    shipping_cost: float,
    ad_spend: float = 0.0,
    region: str = "US",
) -> dict[str, Any]:
    """Compare margins across Amazon FBA, Amazon FBM, TikTok Shop, and Shopify and return a Markdown table."""
    return compare_platform_margins(
        price=price,
        cost=cost,
        shipping_cost=shipping_cost,
        ad_spend=ad_spend,
        region=region,
    )


@mcp.resource(
    "seller-margin://fee-structure/current",
    name="seller_margin_fee_structure_current",
    description="Current fee schedules and refund shrinkage estimates for Amazon FBA/FBM, TikTok Shop, and Shopify.",
    mime_type="application/json",
)
def resource_fee_structure() -> str:
    """Return the current multi-platform fee schedule JSON."""
    return json.dumps(load_fee_rates(), indent=2, ensure_ascii=False)


def create_http_app() -> FastAPI:
    """Build the FastAPI ASGI application exposing Streamable HTTP MCP at /mcp."""
    mcp_http_app = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        json_response=True,
        stateless_http=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        host="0.0.0.0",
    )

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        init_db()
        async with mcp.session_manager.run():
            yield

    fastapi_app = FastAPI(
        title="Seller Margin MCP",
        version="0.1.0",
        description="Remote Streamable HTTP MCP server for cross-platform e-commerce profit modeling.",
        lifespan=lifespan,
    )

    fastapi_app.add_middleware(MCPAuthRateLimitMiddleware, protected_prefix="/mcp")

    @fastapi_app.get("/health")
    async def health_check() -> dict[str, str]:
        return {"status": "ok", "service": "seller-margin-mcp"}

    @fastapi_app.post("/webhooks/creem")
    async def creem_webhook(request: Request) -> JSONResponse:
        webhook_secret = os.getenv("CREEM_WEBHOOK_SECRET", "").strip()
        if not webhook_secret:
            logger.error("CREEM_WEBHOOK_SECRET is not configured")
            return JSONResponse(
                status_code=503,
                content={"error": "Webhook secret not configured."},
            )

        raw_body = await request.body()
        signature = request.headers.get("creem-signature", "")
        if not verify_creem_signature(raw_body, signature, webhook_secret):
            logger.warning("Rejected Creem webhook with invalid signature")
            return JSONResponse(
                status_code=401,
                content={"error": "Invalid webhook signature."},
            )

        try:
            payload = json.loads(raw_body)
        except json.JSONDecodeError:
            return JSONResponse(
                status_code=400,
                content={"error": "Invalid JSON payload."},
            )

        result = handle_creem_webhook_event(payload)
        return JSONResponse(status_code=200, content=result)

    fastapi_app.mount("/", mcp_http_app)
    return fastapi_app


# ASGI entrypoint for `uvicorn server:app`
app = create_http_app()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Seller Margin MCP server.")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http"],
        default=os.getenv("MCP_TRANSPORT", "stdio"),
        help="Transport mode: 'stdio' (default) or 'streamable-http'.",
    )
    parser.add_argument(
        "--http",
        action="store_true",
        help="Shorthand for --transport streamable-http.",
    )
    parser.add_argument(
        "--host",
        default=os.getenv("HOST", "0.0.0.0"),
        help="Bind host for HTTP mode (default: 0.0.0.0).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("PORT", "8000")),
        help="Bind port for HTTP mode (default: 8000 or $PORT).",
    )
    args = parser.parse_args()

    transport = "streamable-http" if args.http else args.transport
    if transport == "streamable-http":
        logger.info("Starting seller-margin-mcp in Streamable HTTP mode on %s:%d", args.host, args.port)
        uvicorn.run(
            app,
            host=args.host,
            port=args.port,
            log_level=LOG_LEVEL.lower(),
            proxy_headers=True,
            forwarded_allow_ips="*",
        )
    else:
        logger.info("Starting seller-margin-mcp in stdio mode")
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
