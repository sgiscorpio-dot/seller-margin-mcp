"""Unit tests for Seller Margin MCP core calculation tools, fee schedules, and server.json compliance."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from modules.margin import (
    SUPPORTED_PLATFORMS,
    calc_platform_margin,
    compare_platform_margins,
    load_fee_rates,
)
from server import resource_fee_structure


class TestCalcPlatformMargin:
    def test_amazon_fba_us_breakdown_and_breakeven(self) -> None:
        # Price $45, COGS $11, inbound shipping $2, ad_spend $8, US FBA:
        #   referral = 45 * 0.15 = $6.75
        #   fulfillment = $3.40
        #   payment = $0.00
        #   total_platform_fees = $10.15
        #   refund_loss_estimate = 45 * 0.05 = $2.25
        #   total_costs = 11 + 2 + 8 + 10.15 + 2.25 = $33.40
        #   net_profit = 45 - 33.40 = $11.60 (25.78% margin)
        #   profit_before_ads = 19.60 -> breakeven_roas = 45 / 19.60 = 2.30x
        res = calc_platform_margin(
            platform="amazon_fba",
            price=45.0,
            cost=11.0,
            shipping_cost=2.0,
            ad_spend=8.0,
            region="US",
        )
        assert res["platform"] == "amazon_fba"
        assert res["region"] == "US"
        assert res["currency"] == "USD"
        assert res["fees_breakdown"]["referral_fee"] == 6.75
        assert res["fees_breakdown"]["fulfillment_fee"] == 3.40
        assert res["fees_breakdown"]["payment_processing_fee"] == 0.0
        assert res["fees_breakdown"]["total_platform_fees"] == 10.15
        assert res["fees_breakdown"]["refund_loss_estimate"] == 2.25
        assert res["profitability"]["net_profit"] == 11.60
        assert res["profitability"]["net_margin_pct"] == 25.78
        assert res["profitability"]["breakeven_roas"] == 2.30
        assert res["profitability"]["actual_roas"] == 5.62
        assert res["warnings"] == []

        # Plug breakeven_price back in -> net_profit must be ~0
        be_price = res["profitability"]["breakeven_price"]
        be_check = calc_platform_margin(
            platform="amazon_fba",
            price=be_price,
            cost=11.0,
            shipping_cost=2.0,
            ad_spend=8.0,
            region="US",
        )
        assert abs(be_check["profitability"]["net_profit"]) <= 0.02

    def test_amazon_fbm_min_referral_fee_floor(self) -> None:
        # Low-price $1.50 item: 15% = $0.225 < $0.30 min_referral_fee -> $0.30 charged
        res = calc_platform_margin(
            platform="amazon_fbm",
            price=1.50,
            cost=0.30,
            shipping_cost=0.50,
            region="US",
        )
        assert res["fees_breakdown"]["referral_fee"] == 0.30
        assert res["fees_breakdown"]["fulfillment_fee"] == 0.0

        be_price = res["profitability"]["breakeven_price"]
        be_check = calc_platform_margin(
            platform="amazon_fbm",
            price=be_price,
            cost=0.30,
            shipping_cost=0.50,
            region="US",
        )
        assert abs(be_check["profitability"]["net_profit"]) <= 0.02

    def test_shopify_payment_processing_and_zero_referral(self) -> None:
        # Price $50, COGS $12, shipping $5 -> Shopify US: 0% referral, 2.9% + $0.30 = $1.75, 2.5% refund = $1.25
        res = calc_platform_margin(
            platform="shopify",
            price=50.0,
            cost=12.0,
            shipping_cost=5.0,
            region="US",
        )
        assert res["fees_breakdown"]["referral_fee"] == 0.0
        assert res["fees_breakdown"]["payment_processing_fee"] == 1.75
        assert res["fees_breakdown"]["refund_loss_estimate"] == 1.25
        assert res["profitability"]["net_profit"] == 30.00
        assert res["profitability"]["net_margin_pct"] == 60.0
        assert res["profitability"]["breakeven_roas"] == 1.67

    def test_tiktok_shop_uk_unprofitable_warns_roas_and_price(self) -> None:
        res = calc_platform_margin(
            platform="tiktok_shop",
            price=24.0,
            cost=9.0,
            shipping_cost=4.50,
            ad_spend=8.0,
            region="UK",
        )
        assert res["currency"] == "GBP"
        assert res["fees_breakdown"]["referral_fee"] == 2.16  # 9% UK TikTok Shop
        assert res["fees_breakdown"]["refund_loss_estimate"] == 1.44  # 6% refund shrinkage
        assert res["profitability"]["net_profit"] == -1.10
        assert res["profitability"]["breakeven_roas"] == 3.48
        assert res["profitability"]["actual_roas"] == 3.00
        assert len(res["warnings"]) == 2

    def test_unprofitable_before_ads_has_none_breakeven_roas(self) -> None:
        res = calc_platform_margin(
            platform="amazon_fba",
            price=10.0,
            cost=8.0,
            shipping_cost=2.0,
            ad_spend=0.0,
            region="US",
        )
        assert res["profitability"]["profit_before_ads"] < 0
        assert res["profitability"]["breakeven_roas"] is None
        assert any("Break-Even ROAS is unattainable" in w for w in res["warnings"])

    @pytest.mark.parametrize("platform", SUPPORTED_PLATFORMS)
    @pytest.mark.parametrize("region", ["US", "UK", "EU", "CA"])
    def test_all_platforms_and_regions_breakeven_roundtrip(self, platform: str, region: str) -> None:
        res = calc_platform_margin(
            platform=platform,
            price=40.0,
            cost=10.0,
            shipping_cost=4.0,
            ad_spend=3.0,
            region=region,
        )
        be_price = res["profitability"]["breakeven_price"]
        assert be_price > 0
        check = calc_platform_margin(
            platform=platform,
            price=be_price,
            cost=10.0,
            shipping_cost=4.0,
            ad_spend=3.0,
            region=region,
        )
        assert abs(check["profitability"]["net_profit"]) <= 0.02

    def test_invalid_inputs_raise(self) -> None:
        with pytest.raises(ValueError, match="Unsupported platform"):
            calc_platform_margin("ebay", 20.0, 5.0, 3.0)
        with pytest.raises(ValueError, match="Unsupported region"):
            calc_platform_margin("shopify", 20.0, 5.0, 3.0, region="JP")
        with pytest.raises(ValueError, match="non-negative"):
            calc_platform_margin("shopify", -10.0, 5.0, 3.0)


class TestComparePlatformMargins:
    def test_compare_returns_markdown_table_for_all_four_platforms(self) -> None:
        res = compare_platform_margins(price=39.99, cost=9.0, shipping_cost=4.50)
        assert res["region"] == "US"
        assert res["currency"] == "USD"
        assert res["best_platform"] == "shopify"
        assert len(res["platforms"]) == 4

        # Verify descending net profit ordering
        profits = [p["net_profit"] for p in res["platforms"]]
        assert profits == sorted(profits, reverse=True)

        # Verify Markdown table structure and all platform names
        md = res["markdown_table"]
        assert md.startswith("| Platform |")
        for name in ("Amazon FBA", "Amazon FBM", "TikTok Shop", "Shopify"):
            assert name in md
        assert len(md.splitlines()) == 6  # header + separator + 4 platform rows


class TestResourcesAndCompliance:
    def test_fee_structure_resource_returns_valid_json(self) -> None:
        raw = resource_fee_structure()
        parsed = json.loads(raw)
        assert set(parsed["platforms"].keys()) == set(SUPPORTED_PLATFORMS)
        assert set(parsed["regions"].keys()) >= {"US", "UK", "EU", "CA"}
        assert parsed == load_fee_rates()

    def test_server_json_registry_compliance(self) -> None:
        server_json_path = Path(__file__).resolve().parent.parent / "server.json"
        data = json.loads(server_json_path.read_text(encoding="utf-8"))
        assert data["name"] == "io.github.sgiscorpio-dot/seller-margin-mcp"
        assert isinstance(data["description"], str)
        assert 1 <= len(data["description"]) <= 100
        assert data["remotes"][0]["type"] == "streamable-http"
        assert data["remotes"][0]["url"].endswith("/mcp")
