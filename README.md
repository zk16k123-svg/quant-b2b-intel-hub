# Quant & B2B Intelligence Hub — Live Terminal & MCP Server

[![Refresh Live Quant & B2B Intel Feed](https://github.com/zk16k123-svg/quant-b2b-intel-hub/actions/workflows/refresh-live-intel.yml/badge.svg)](https://github.com/zk16k123-svg/quant-b2b-intel-hub/actions/workflows/refresh-live-intel.yml)
[![Live Terminal](https://img.shields.io/badge/Live_Terminal-GitHub_Pages-16A34A)](https://zk16k123-svg.github.io/quant-b2b-intel-hub/)
[![MCP Compatible](https://img.shields.io/badge/MCP-Claude_%7C_Cursor_%7C_Windsurf_%7C_Cline-0B0C0E)](https://github.com/zk16k123-svg/quant-b2b-intel-hub#mcp-server-setup-claude-desktop--cursor--windsurf--cline)

**Live Public Terminal (Refreshed Hourly 24/7):**  
**[https://zk16k123-svg.github.io/quant-b2b-intel-hub/](https://zk16k123-svg.github.io/quant-b2b-intel-hub/)**

Real-time institutional market intelligence terminal and **Model Context Protocol (MCP)** server connecting AI Agents, quantitative researchers, and growth engineers to four production **Apify Cloud Actors**:

| Intelligence Stream | Apify Cloud Actor | Full Cloud Scope |
|---|---|---|
| **01. Prediction Market Arbitrage** | [`conscious_chuckwalla/prediction-market-arb-intel`](https://apify.com/conscious_chuckwalla/prediction-market-arb-intel) | **3,400+ active Polymarket & Kalshi contracts**, L2 CLOB orderbooks, `$1,000` VWAP slippage, cross-venue arbitrage, NegRisk sum-to-one baskets & near-expiry yield bonds |
| **02. Crypto Perp Funding Carry** | [`conscious_chuckwalla/crypto-funding-rate-carry-arb`](https://apify.com/conscious_chuckwalla/crypto-funding-rate-carry-arb) | **650+ perpetual markets** (Hyperliquid, Kraken Futures, dYdX v4 & more), OI-filtered delta-neutral carry spreads, realized stability & notional USD yield sizing |
| **03. B2B Shopify Lead & Tech Stack** | [`conscious_chuckwalla/shopify-leads-tech-stack-intel`](https://apify.com/conscious_chuckwalla/shopify-leads-tech-stack-intel) | **Verified DTC merchant emails**, social profiles, SKU/AOV catalog pricing & **40+ SaaS / pixel signatures** (Klaviyo, Attentive, Recharge, Gorgias, Meta/TikTok Pixel) |
| **04. SEC EDGAR Filings, Form 4 & XBRL** | [`conscious_chuckwalla/sec-edgar-filings-insider-intel`](https://apify.com/conscious_chuckwalla/sec-edgar-filings-insider-intel) | **Sub-4s SEC EDGAR 10-K/10-Q/8-K/DEF 14A/S-1 filings** with Markdown excerpts, parsed **Form 4 XML insider buy/sell signals** (Rule 10b5-1 detection) & **US-GAAP XBRL financials** (Revenue, FCF, Cash, Debt, EPS YoY/QoQ) |

---

## Architecture: Hourly Public Preview + On-Demand Full Depth

1. **7×24 Automated Public Snapshot (`docs/data/live_feed.json`)**:
   - Updated every hour (`12 * * * *` UTC) via `.github/workflows/refresh-live-intel.yml` using zero-dependency Python 3.11 stdlib (`scripts/update_live_preview.py`).
   - Queries official public read-only endpoints across **Polymarket Gamma**, **Kalshi Trade API v2**, **Hyperliquid**, **Kraken Futures**, and **dYdX v4**.
2. **Interactive Web Terminal (`docs/index.html`)**:
   - Live cross-venue arbitrage & perpetual carry matrix, interactive notional yield calculator (`$10k` / `$50k` / `$100k` / custom), B2B Shopify lead segment explorer, and one-click MCP / Python / cURL snippets.
3. **Tri-Tier MCP Server (`mcp_server.py` v1.3.0)**:
   - **Tier 1A — Zero-Signup On-Chain USDC Pass (`payment_tx` or `USDC_PAYMENT_TX`)**: Autonomous AI agents and developers can send **`>= 0.25 USDC`** on **Base Mainnet** or **Solana Mainnet** and pass the transaction hash/signature (`payment_tx`) to unlock 100% real-time unredacted live queries immediately—verified directly against Base/Solana RPCs in `<1.5s`, zero platform registration, zero middleman fee!
   - **Tier 1B — With `APIFY_TOKEN` set**: Executes synchronous on-demand cloud runs (`run-sync-get-dataset-items`) against `conscious_chuckwalla/*` on Apify Cloud.
   - **Tier 0 — Zero-Auth Teaser Preview**: Seamless fallback to the hourly `live_feed.json` preview so agents work immediately on first install.

---

## Instant Zero-Signup On-Chain USDC Unlock (Built for AI Agents & Wallets)

No web signup, OAuth, or credit card required. Send official Circle **USDC** on **Base Mainnet** or **Solana Mainnet**, then pass `payment_tx` to any MCP tool call (or set `USDC_PAYMENT_TX` in MCP `env`):

| Network | Official USDC Contract / Mint | Treasury Recipient Address |
|---|---|---|
| **Base Mainnet** (`Chain ID 8453`) | `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913` | `0xfd2501C23988d964cEc7d6F73de5260Ade7f5513` |
| **Solana Mainnet** | `EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v` | `9tQL4dqZumquzXaESRVHtP6XV2XCmJn1s7rviEtLQ3b1` |

| Pass Tier | Minimum Transfer | Duration | Scope |
|---|---:|---:|---|
| **`48h_sprint_pass`** | **`0.25 USDC`** | **48 Hours** | Unlimited live queries across all 4 intelligence engines |
| **`30d_pro_agent_pass`** | **`2.00 USDC`** | **30 Days** | Unlimited live queries across all 4 intelligence engines |
| **`365d_institutional_desk_pass`** | **`9.00 USDC`** | **365 Days** | Unlimited live queries across all 4 intelligence engines |

```json
{
  "mcpServers": {
    "quant-b2b-intel": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/zk16k123-svg/quant-b2b-intel-hub",
        "quant-b2b-intel-mcp"
      ],
      "env": {
        "USDC_PAYMENT_TX": "0xYOUR_BASE_USDC_TX_HASH_OR_SOLANA_SIGNATURE"
      }
    }
  }
}
```

---

## Alternative: Apify Cloud MCP Setup (Claude Desktop / Cursor / Windsurf / VS Code / Cline)

Grab your free Apify API token (`$5/month` free Apify Store credit automatically included on every free account!) at **[console.apify.com/settings/integrations](https://console.apify.com/settings/integrations)** to unlock full real-time dataset runs across all 3,400+ prediction contracts, 650+ perpetuals, SEC EDGAR Form 4 + XBRL filings, and live Shopify store leads.

### Option 0: Zero-Install Hosted Cloud Streamable-HTTP MCP (Recommended — Instant Cloud Execution)

No local Python, Git, or Docker install required—connect Claude, Cursor, Windsurf, VS Code Copilot, or Cline straight to Apify's hosted MCP gateway:

```json
{
  "mcpServers": {
    "quant-sec-b2b-cloud": {
      "type": "streamable-http",
      "url": "https://mcp.apify.com?tools=conscious_chuckwalla/prediction-market-arb-intel,conscious_chuckwalla/crypto-funding-rate-carry-arb,conscious_chuckwalla/shopify-leads-tech-stack-intel,conscious_chuckwalla/sec-edgar-filings-insider-intel",
      "headers": {
        "Authorization": "Bearer apify_api_YOUR_FREE_TOKEN"
      }
    }
  }
}
```

### AI / LLM Machine-Readable Specifications (GEO & OpenAPI 3.1)

- **LLM Directory (`llmstxt.org`)**: [`https://zk16k123-svg.github.io/quant-b2b-intel-hub/llms.txt`](https://zk16k123-svg.github.io/quant-b2b-intel-hub/llms.txt) · Full Technical Reference: [`llms-full.txt`](https://zk16k123-svg.github.io/quant-b2b-intel-hub/llms-full.txt)
- **OpenAPI 3.1.0 Spec (Custom GPT Actions / LangChain / Dify / n8n)**: [`openapi.json`](https://zk16k123-svg.github.io/quant-b2b-intel-hub/openapi.json)
- **Live Hourly Alpha & Autonomous GEO Dashboard**: [`reports/latest-market-alpha.html`](https://zk16k123-svg.github.io/quant-b2b-intel-hub/reports/latest-market-alpha.html)
- **Dedicated Specification & Benchmark Pages**:
  1. [Polymarket & Kalshi Arbitrage & L2 Slippage API](https://zk16k123-svg.github.io/quant-b2b-intel-hub/polymarket-kalshi-arbitrage-api.html)
  2. [Crypto Perpetual Funding Rate & Delta-Neutral Carry API](https://zk16k123-svg.github.io/quant-b2b-intel-hub/crypto-funding-rate-arbitrage-api.html)
  3. [Shopify Store Leads, Verified Emails & 46+ Tech Stack API](https://zk16k123-svg.github.io/quant-b2b-intel-hub/shopify-leads-tech-stack-api.html)
  4. [SEC EDGAR Filings, Form 4 Rule 10b5-1 & US-GAAP XBRL API](https://zk16k123-svg.github.io/quant-b2b-intel-hub/sec-edgar-form4-xbrl-api.html)

### Option A: Local Bridge via `uvx`

Add to `claude_desktop_config.json` or `.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "quant-b2b-intel": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/zk16k123-svg/quant-b2b-intel-hub",
        "quant-b2b-intel-mcp"
      ],
      "env": {
        "APIFY_TOKEN": "apify_api_YOUR_TOKEN_HERE"
      }
    }
  }
}
```

### Option B: Direct Python Execution (Zero External Dependencies Required)

`mcp_server.py` includes a built-in Python 3.10+ stdlib JSON-RPC 2.0 stdio transport—you can run it directly after cloning without installing a single package:

```bash
git clone https://github.com/zk16k123-svg/quant-b2b-intel-hub.git
cd quant-b2b-intel-hub
python mcp_server.py
```

```json
{
  "mcpServers": {
    "quant-b2b-intel": {
      "command": "python",
      "args": ["/absolute/path/to/quant-b2b-intel-hub/mcp_server.py"],
      "env": {
        "APIFY_TOKEN": "apify_api_YOUR_TOKEN_HERE"
      }
    }
  }
}
```

### Exposed MCP Tools (7 Tools)

- `verify_usdc_payment_pass(payment_tx)` — Verify a Base (`0x...`) or Solana USDC tx on-chain and cache the local pass until expiry
- `get_usdc_unlock_instructions()` — Return Base & Solana USDC payment addresses, contracts, pass tiers, and active pass status
- `scan_prediction_market_arbitrage(mode, search_query, max_results, include_orderbook_depth, payment_tx)`
- `scan_crypto_funding_carry(min_net_apr_pct, min_oi_usd, notional_usd, symbol_filter, max_results, payment_tx)`
- `enrich_shopify_b2b_leads(niche_keyword, domains, required_tech, max_leads, payment_tx)`
- `scan_sec_edgar_filings_and_insiders(tickers, form_types, include_financials, include_insider_signals, max_filings_per_company, payment_tx)`
- `get_live_terminal_summary()`

---

## Direct REST API & Python Quickstart

### 1. Polymarket & Kalshi Arbitrage + L2 Orderbook Slippage

```bash
curl -X POST "https://api.apify.com/v2/acts/conscious_chuckwalla~prediction-market-arb-intel/run-sync-get-dataset-items?token=$APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "mode": "all",
    "venues": ["polymarket", "kalshi"],
    "minVolume24h": 1000,
    "includeOrderbookDepth": true,
    "maxResults": 100
  }'
```

### 2. Crypto Perpetual Funding-Rate Delta-Neutral Carry

```bash
curl -X POST "https://api.apify.com/v2/acts/conscious_chuckwalla~crypto-funding-rate-carry-arb/run-sync-get-dataset-items?token=$APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "minNetSpreadAprPct": 10.0,
    "minOpenInterestUsd": 100000,
    "notionalUsd": 50000,
    "maxResults": 50
  }'
```

### 3. Shopify Store Leads, Verified Emails & Tech Stack Enricher

```bash
curl -X POST "https://api.apify.com/v2/acts/conscious_chuckwalla~shopify-leads-tech-stack-intel/run-sync-get-dataset-items?token=$APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "searchQuery": "specialty coffee",
    "requiredTechStack": ["Klaviyo"],
    "maxResults": 50
  }'
```

### 4. SEC EDGAR Filings, Form 4 Insider Signals & XBRL Financials

```bash
curl -X POST "https://api.apify.com/v2/acts/conscious_chuckwalla~sec-edgar-filings-insider-intel/run-sync-get-dataset-items?token=$APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "tickers": ["NVDA", "AAPL", "MSFT"],
    "formTypes": ["10-K", "10-Q", "8-K", "4"],
    "includeFinancials": true,
    "includeInsiderSignals": true,
    "maxFilingsPerCompany": 10
  }'
```

---

## Refreshing the Public Feed Locally

```bash
python scripts/update_live_preview.py
```

Writes fresh market telemetry to `docs/data/live_feed.json` using only the Python 3.11 standard library.

## License

MIT — Data provided strictly for quantitative research, engineering, and informational workflows. Not financial advice.
