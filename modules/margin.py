"""Cross-platform e-commerce profit margin and break-even calculator module."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger("seller_margin.margin")

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
FEE_RATES_PATH = DATA_DIR / "fee_rates.json"

SUPPORTED_PLATFORMS: tuple[str, ...] = (
    "amazon_fba",
    "amazon_fbm",
    "tiktok_shop",
    "shopify",
)

PLATFORM_ALIASES: dict[str, str] = {
    "amazon-fba": "amazon_fba",
    "fba": "amazon_fba",
    "amazon-fbm": "amazon_fbm",
    "fbm": "amazon_fbm",
    "tiktok-shop": "tiktok_shop",
    "tiktok": "tiktok_shop",
    "shopify_payments": "shopify",
}

REGION_ALIASES: dict[str, str] = {
    "UNITED STATES": "US",
    "USA": "US",
    "UNITED KINGDOM": "UK",
    "GB": "UK",
    "EUROPE": "EU",
    "CANADA": "CA",
}


def load_fee_rates(path: Path | None = None) -> dict[str, Any]:
    """Load platform fee schedules and refund shrinkage estimates from JSON."""
    target = path or FEE_RATES_PATH
    with target.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _normalize_platform(platform: str) -> str:
    """Normalize platform string to canonical key."""
    key = (platform or "").strip().lower().replace(" ", "_")
    return PLATFORM_ALIASES.get(key, key)


def _normalize_region(region: str) -> str:
    """Normalize region code or country name to canonical key."""
    key = (region or "US").strip().upper()
    return REGION_ALIASES.get(key, key)


def calc_platform_margin(
    platform: str,
    price: float,
    cost: float,
    shipping_cost: float,
    ad_spend: float = 0.0,
    region: str = "US",
) -> dict[str, Any]:
    """Calculate true net profit, margin %, break-even price, and break-even ROAS for a platform.

    Args:
        platform: Target sales channel ('amazon_fba', 'amazon_fbm', 'tiktok_shop', 'shopify').
        price: Selling price charged to the customer.
        cost: Unit cost of goods sold (COGS: manufacturing, packaging, prep).
        shipping_cost: Seller's shipping cost (outbound shipping label for FBM/TikTok/Shopify,
            or per-unit inbound freight to warehouse for Amazon FBA).
        ad_spend: Per-unit advertising spend / CPA (default 0.0).
        region: Market region code ('US', 'UK', 'EU', 'CA'; default 'US').

    Returns:
        Structured dictionary with fee breakdown, refund loss estimate, profitability metrics,
        break-even price, break-even ROAS, and actionable warnings.
    """
    if price < 0 or cost < 0 or shipping_cost < 0 or ad_spend < 0:
        raise ValueError("price, cost, shipping_cost, and ad_spend must be non-negative.")

    fee_data = load_fee_rates()
    platform_key = _normalize_platform(platform)
    platforms_cfg = fee_data.get("platforms", {})
    if platform_key not in platforms_cfg:
        supported = ", ".join(SUPPORTED_PLATFORMS)
        raise ValueError(f"Unsupported platform '{platform}'. Supported platforms: {supported}.")

    region_key = _normalize_region(region)
    regions_meta = fee_data.get("regions", {})
    platform_cfg = platforms_cfg[platform_key]
    region_rates = platform_cfg.get("regions", {})
    if region_key not in region_rates or region_key not in regions_meta:
        supported_regions = ", ".join(sorted(region_rates.keys()))
        raise ValueError(f"Unsupported region '{region}'. Supported regions: {supported_regions}.")

    rates = region_rates[region_key]
    currency = regions_meta[region_key]["currency"]
    currency_symbol = regions_meta[region_key].get("currency_symbol", "$")
    display_name = platform_cfg.get("display_name", platform_key)

    referral_rate = float(rates["referral_fee_rate"])
    min_referral_fee = float(rates.get("min_referral_fee", 0.0))
    fulfillment_fee = float(rates.get("fulfillment_fee_fixed", 0.0))
    payment_rate = float(rates.get("payment_processing_fee_rate", 0.0))
    payment_fixed = float(rates.get("payment_processing_fixed_fee", 0.0))
    refund_loss_rate = float(rates.get("refund_loss_rate", 0.0))

    # Fee & shrinkage calculations
    if price > 0:
        raw_referral = price * referral_rate
        referral_fee = (
            max(raw_referral, min_referral_fee)
            if (referral_rate > 0.0 or min_referral_fee > 0.0)
            else 0.0
        )
        payment_processing_fee = (price * payment_rate) + payment_fixed
        refund_loss_estimate = price * refund_loss_rate
    else:
        referral_fee = 0.0
        payment_processing_fee = 0.0
        refund_loss_estimate = 0.0

    total_platform_fees = referral_fee + fulfillment_fee + payment_processing_fee
    total_costs = cost + shipping_cost + ad_spend + total_platform_fees + refund_loss_estimate
    net_profit = price - total_costs
    net_margin_pct = (net_profit / price * 100.0) if price > 0 else 0.0

    direct_outlay = cost + shipping_cost + ad_spend
    roi_pct = (net_profit / direct_outlay * 100.0) if direct_outlay > 0 else 0.0

    # Break-Even Selling Price (net_profit == 0 holding cost, shipping_cost, ad_spend constant)
    fixed_costs = cost + shipping_cost + ad_spend + fulfillment_fee + payment_fixed
    variable_rate_sum = referral_rate + payment_rate + refund_loss_rate
    if variable_rate_sum < 1.0:
        breakeven_price = fixed_costs / (1.0 - variable_rate_sum)
        # Handle minimum referral fee floor (e.g., Amazon $0.30 minimum referral fee)
        if min_referral_fee > 0.0 and (breakeven_price * referral_rate) < min_referral_fee:
            non_referral_var = payment_rate + refund_loss_rate
            breakeven_price = (fixed_costs + min_referral_fee) / (1.0 - non_referral_var)
        breakeven_price = max(0.0, breakeven_price)
    else:
        breakeven_price = 0.0

    # Break-Even ROAS: Revenue / Max Ad Spend before net profit hits zero
    # Max sustainable ad spend = profit before ad_spend
    profit_before_ads = price - (cost + shipping_cost + total_platform_fees + refund_loss_estimate)
    if price > 0 and profit_before_ads > 0:
        breakeven_roas: float | None = round(price / profit_before_ads, 2)
        max_cpa_breakeven = round(profit_before_ads, 2)
    else:
        breakeven_roas = None
        max_cpa_breakeven = 0.0

    actual_roas: float | None = round(price / ad_spend, 2) if (ad_spend > 0 and price > 0) else None

    warnings: list[str] = []
    if net_profit < 0:
        warnings.append(
            f"Unprofitable on {display_name}: losing {currency_symbol}{abs(net_profit):.2f} per unit. "
            f"Raise selling price to at least {currency_symbol}{breakeven_price:.2f} to break even."
        )
    elif net_margin_pct < 15.0:
        warnings.append(
            f"Thin net margin ({net_margin_pct:.1f}%) on {display_name}. "
            "Little cushion for CPC increases, promo discounts, or higher return spikes."
        )

    if profit_before_ads <= 0 and price > 0:
        warnings.append(
            "Product loses money before any ad spend; Break-Even ROAS is unattainable at this price."
        )
    elif actual_roas is not None and breakeven_roas is not None and actual_roas < breakeven_roas:
        warnings.append(
            f"Current ROAS ({actual_roas:.2f}x) is below Break-Even ROAS ({breakeven_roas:.2f}x). "
            f"Keep ad spend <= {currency_symbol}{max_cpa_breakeven:.2f}/unit to stay profitable."
        )

    logger.debug(
        "Calculated margin platform=%s region=%s price=%.2f net=%.2f margin=%.2f%%",
        platform_key,
        region_key,
        price,
        net_profit,
        net_margin_pct,
    )

    return {
        "platform": platform_key,
        "platform_name": display_name,
        "region": region_key,
        "currency": currency,
        "currency_symbol": currency_symbol,
        "inputs": {
            "price": round(price, 2),
            "cost": round(cost, 2),
            "shipping_cost": round(shipping_cost, 2),
            "ad_spend": round(ad_spend, 2),
        },
        "rates_applied": {
            "referral_fee_rate_pct": round(referral_rate * 100.0, 2),
            "min_referral_fee": round(min_referral_fee, 2),
            "fulfillment_fee_fixed": round(fulfillment_fee, 2),
            "payment_processing_fee_rate_pct": round(payment_rate * 100.0, 2),
            "payment_processing_fixed_fee": round(payment_fixed, 2),
            "refund_loss_rate_pct": round(refund_loss_rate * 100.0, 2),
        },
        "fees_breakdown": {
            "referral_fee": round(referral_fee, 2),
            "fulfillment_fee": round(fulfillment_fee, 2),
            "payment_processing_fee": round(payment_processing_fee, 2),
            "total_platform_fees": round(total_platform_fees, 2),
            "effective_platform_fee_rate_pct": round(
                (total_platform_fees / price * 100.0) if price > 0 else 0.0, 2
            ),
            "refund_loss_estimate": round(refund_loss_estimate, 2),
        },
        "profitability": {
            "total_costs": round(total_costs, 2),
            "profit_before_ads": round(profit_before_ads, 2),
            "net_profit": round(net_profit, 2),
            "net_margin_pct": round(net_margin_pct, 2),
            "roi_pct": round(roi_pct, 2),
            "breakeven_price": round(breakeven_price, 2),
            "breakeven_roas": breakeven_roas,
            "max_cpa_breakeven": max_cpa_breakeven,
            "actual_roas": actual_roas,
        },
        "shipping_cost_note": platform_cfg.get("shipping_cost_note", ""),
        "warnings": warnings,
    }


def compare_platform_margins(
    price: float,
    cost: float,
    shipping_cost: float,
    ad_spend: float = 0.0,
    region: str = "US",
) -> dict[str, Any]:
    """Compare true net profit and margin for a product across all supported platforms.

    Returns a Markdown comparison table alongside structured per-platform metrics.
    """
    results = [
        calc_platform_margin(
            platform=p,
            price=price,
            cost=cost,
            shipping_cost=shipping_cost,
            ad_spend=ad_spend,
            region=region,
        )
        for p in SUPPORTED_PLATFORMS
    ]

    # Sort descending by net profit to highlight the highest-margin channel first
    ranked = sorted(results, key=lambda r: r["profitability"]["net_profit"], reverse=True)
    best = ranked[0]
    worst = ranked[-1]
    sym = best["currency_symbol"]
    currency = best["currency"]
    region_key = best["region"]

    lines = [
        "| Platform | Platform Fees | Refund Est. | Net Profit | Net Margin | Break-Even Price | Break-Even ROAS |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    rows: list[dict[str, Any]] = []
    for item in ranked:
        fees = item["fees_breakdown"]["total_platform_fees"]
        refund_est = item["fees_breakdown"]["refund_loss_estimate"]
        net_profit = item["profitability"]["net_profit"]
        margin_pct = item["profitability"]["net_margin_pct"]
        be_price = item["profitability"]["breakeven_price"]
        be_roas = item["profitability"]["breakeven_roas"]

        profit_str = (
            f"-{sym}{abs(net_profit):.2f}" if net_profit < 0 else f"{sym}{net_profit:.2f}"
        )
        roas_str = f"{be_roas:.2f}x" if be_roas is not None else "N/A"
        lines.append(
            f"| {item['platform_name']} | {sym}{fees:.2f} | {sym}{refund_est:.2f} | "
            f"{profit_str} | {margin_pct:.2f}% | {sym}{be_price:.2f} | {roas_str} |"
        )
        rows.append(
            {
                "platform": item["platform"],
                "platform_name": item["platform_name"],
                "total_platform_fees": fees,
                "refund_loss_estimate": refund_est,
                "net_profit": net_profit,
                "net_margin_pct": margin_pct,
                "breakeven_price": be_price,
                "breakeven_roas": be_roas,
            }
        )

    markdown_table = "\n".join(lines)
    spread = round(best["profitability"]["net_profit"] - worst["profitability"]["net_profit"], 2)
    summary = (
        f"Best channel: {best['platform_name']} "
        f"({sym}{best['profitability']['net_profit']:.2f} net profit, "
        f"{best['profitability']['net_margin_pct']:.2f}% margin) — "
        f"{sym}{spread:.2f}/unit ahead of {worst['platform_name']}."
    )

    return {
        "region": region_key,
        "currency": currency,
        "inputs": {
            "price": round(price, 2),
            "cost": round(cost, 2),
            "shipping_cost": round(shipping_cost, 2),
            "ad_spend": round(ad_spend, 2),
        },
        "best_platform": best["platform"],
        "best_platform_name": best["platform_name"],
        "summary": summary,
        "markdown_table": markdown_table,
        "platforms": rows,
        "note": (
            "Amazon FBA adds its outbound FBA fulfillment fee on top of your shipping_cost (inbound freight), "
            "while Amazon FBM, TikTok Shop, and Shopify treat shipping_cost as outbound seller shipping."
        ),
    }
