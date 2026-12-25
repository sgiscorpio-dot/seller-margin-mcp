# Seller Margin MCP

**Cross-platform e-commerce profit margin, fee, refund shrinkage, and Break-Even ROAS calculator for Amazon FBA, Amazon FBM, TikTok Shop, and Shopify — built for Claude Desktop, Cursor, and AI agents via the Model Context Protocol (MCP).**

Stop guessing marketplace fees or overlooking return shrinkage and ad-spend break-even limits. Compare unit economics side-by-side before you launch a SKU or scale paid traffic.

---

## Try These 3 Prompts

Connect `https://seller-margin-mcp-439283107438.us-east1.run.app/mcp` (no API key needed for 3 free checks/day) and run these prompts to see real calculations:

### 1. Compare All 4 Channels Side-by-Side (Instant Markdown Table)
> `Compare my true net profit and margin across Amazon FBA, Amazon FBM, TikTok Shop, and Shopify for a $39.99 product with $9.00 COGS and $4.50 shipping.`

**What you'll see:**
| Platform | Platform Fees | Refund Est. | Net Profit | Net Margin | Break-Even Price | Break-Even ROAS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Shopify | $1.46 | $1.00 | $24.03 | 60.09% | $14.59 | 1.66x |
| TikTok Shop | $2.40 | $2.40 | $21.69 | 54.24% | $15.34 | 1.84x |
| Amazon FBM | $6.00 | $1.40 | $19.09 | 47.74% | $16.56 | 2.09x |
| Amazon FBA | $9.40 | $2.00 | $15.09 | 37.74% | $21.12 | 2.65x |

### 2. Model Amazon FBA Unit Economics with Paid Ads & Break-Even ROAS
> `Calculate my US Amazon FBA net margin, break-even price, and break-even ROAS for a $45 item with $11 COGS, $2 inbound freight, and $8 per-unit ad spend.`

**What you'll see:**
- Exact fee breakdown: 15% referral fee ($6.75), standard FBA fulfillment fee ($3.40), and 5% FBA refund shrinkage estimate ($2.25)
- True net profit: **$11.60/unit (25.78% net margin, 55.24% ROI)**
- Break-Even Price: **$30.50** | Break-Even ROAS: **2.30x** (max CPA **$19.60** vs. your current **5.62x** ROAS)

### 3. Catch an Unprofitable TikTok Shop UK Ad Campaign Early
> `Check my UK TikTok Shop profitability for a £24 product with £9 COGS, £4.50 shipping, and £8 ad spend.`

**What you'll see:**
- Regional UK 9% referral fee (£2.16) + 6% impulse-return shrinkage estimate (£1.44)
- Instant unprofitable alert: **losing £1.10/unit (-4.58% margin)**
- Exact fix: raise price to at least **£25.29**, or cut CPA to **<= £6.90** (Break-Even ROAS **3.48x** vs. current **3.00x**)

---

## Free vs. Pro

| Feature | Free Tier (3 checks/day) | Pro Plan ($12/mo) |
| --- | --- | --- |
| Quick SKU margin spot-checks | 3 tool calls/day (no sign-up) | Unlimited calls |
| Multi-SKU catalog & ad-spend sensitivity runs | Limited | Unlimited |
| All 4 platforms (`amazon_fba`, `amazon_fbm`, `tiktok_shop`, `shopify`) | Included | Included |
| Multi-region rates (`US`, `UK`, `EU`, `CA`) + refund shrinkage & Break-Even ROAS | Included | Included |

---

## Tools & Resources

### 1. `calc_platform_margin`
Calculate true unit profit, net margin %, platform fees, refund shrinkage estimate, Break-Even Price, and Break-Even ROAS.

**Parameters:**
- `platform`: `"amazon_fba" | "amazon_fbm" | "tiktok_shop" | "shopify"`
- `price`: Selling price (`float`)
- `cost`: Unit COGS (`float`)
- `shipping_cost`: Seller shipping cost — outbound label for FBM/TikTok/Shopify, or per-unit inbound freight for Amazon FBA (`float`)
- `ad_spend`: Per-unit ad spend / CPA (`float`, default `0.0`)
- `region`: `"US" | "UK" | "EU" | "CA"` (default `"US"`)

### 2. `compare_platform_margins`
Compare the same product across all 4 platforms (`amazon_fba`, `amazon_fbm`, `tiktok_shop`, `shopify`) and return a ranked Markdown comparison table plus structured metrics.

**Parameters:**
- `price`: Selling price (`float`)
- `cost`: Unit COGS (`float`)
- `shipping_cost`: Seller shipping cost (`float`)
- `ad_spend`: Optional per-unit ad spend (`float`, default `0.0`)
- `region`: Optional market region (`"US" | "UK" | "EU" | "CA"`, default `"US"`)

### Resource: `seller-margin://fee-structure/current`
Returns the full JSON fee and refund shrinkage schedule (`data/fee_rates.json`).

---

## Client Configuration

### Remote Streamable HTTP (Claude Desktop / Cursor)

```json
{
  "mcpServers": {
    "seller-margin": {
      "url": "https://seller-margin-mcp-439283107438.us-east1.run.app/mcp",
      "headers": {
        "Authorization": "Bearer sm_live_YOUR_API_KEY"
      }
    }
  }
}
```

> **Free Tier**: Omit the `Authorization` header for up to **3 free tool calls/day** per IP/client (MCP handshake and `tools/list` never count against quota). Exceeding the daily limit returns HTTP `429`.

### Local `stdio` Mode

```json
{
  "mcpServers": {
    "seller-margin": {
      "command": "uv",
      "args": ["--directory", "/path/to/seller-margin-mcp", "run", "server.py"]
    }
  }
}
```

---

## Quick Start & Local Development

```bash
# 1. Install dependencies
uv sync

# 2. Copy environment template
cp .env.example .env

# 3. Run unit & HTTP auth/rate-limit tests
uv run pytest -v

# 4. Run Streamable HTTP server locally
DEV_MODE=true uv run python server.py --http --port 8000
```

Endpoints in HTTP mode:
- `GET /health` — Health check (`{"status": "ok", "service": "seller-margin-mcp"}`)
- `POST /mcp` — Streamable HTTP MCP endpoint (protected by daily 3-call free quota / Bearer Pro key)
- `POST /webhooks/creem` — HMAC-SHA256 verified Creem billing webhook for automatic Pro key provisioning

---

## Docker & Cloud Run

```bash
docker build -t seller-margin-mcp .
docker run --rm -p 8000:8000 -e DEV_MODE=true seller-margin-mcp
```

```bash
gcloud run deploy seller-margin-mcp \
  --source . \
  --region us-central1 \
  --allow-unauthenticated \
  --set-env-vars "CREEM_ENV=live,CREEM_WEBHOOK_SECRET=whsec_xxx,UPGRADE_URL=https://www.creem.io/checkout/seller-margin-pro,FREE_DAILY_LIMIT=3"
```

---

## Disclaimer

Fee schedules and refund shrinkage estimates are baseline seller models for planning purposes; verify exact category referral tiers, FBA size-tier weights, and local tax rules in your seller dashboard.
