#!/usr/bin/env python3
"""Zero-dependency (Python 3.10+ stdlib) real-time data engines for unlocked USDC passes.

When a caller unlocks via an on-chain Base or Solana USDC pass (`usdc_payment_verifier.py`),
these 4 engines query official upstream feeds in real time with ZERO redaction and ZERO need
for an Apify account:
1. `live_scan_prediction_markets` — Polymarket Gamma + CLOB L2 orderbooks + Kalshi v2
2. `live_scan_crypto_funding_carry` — Hyperliquid + Kraken Futures + dYdX v4 delta-neutral carry
3. `live_enrich_shopify_b2b_leads` — Live Shopify `/products.json` + HTML tech-stack/email/social enricher
4. `live_scan_sec_edgar` — Live SEC EDGAR submissions, US-GAAP XBRL financials & Form 4 insider XML parser
"""

from __future__ import annotations

import concurrent.futures
import datetime as dt
import gzip
import json
import re
import statistics
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from typing import Any

USER_AGENT = "QuantB2BIntelHub/1.3 (+https://zk16k123-svg.github.io/quant-b2b-intel-hub/)"
SEC_USER_AGENT = "QuantB2BIntelResearch/1.3 (research@quantb2b.io)"
HOURS_PER_YEAR = 24.0 * 365.0
ANNUALIZED_EXEC_FEE_DRAG_PCT = 0.85

STOPWORDS = frozenset(
    {
        "will", "the", "be", "in", "on", "at", "by", "to", "of", "for", "a", "an",
        "or", "and", "before", "after", "during", "this", "next", "year", "win",
        "who", "what", "above", "below", "over", "under", "than", "more", "less",
        "hit", "reach", "price", "market",
    }
)


def _utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _to_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        out = float(val)
        return out if out == out else None
    except (TypeError, ValueError):
        return None


def _http_get_bytes(url: str, *, headers: dict[str, str] | None = None, timeout: float = 14.0) -> bytes:
    hdrs = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json, text/html, application/xml, text/xml, */*",
        "Accept-Encoding": "gzip, identity",
    }
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        enc = (resp.headers.get("Content-Encoding") or "").lower()
        if "gzip" in enc or raw[:2] == b"\x1f\x8b":
            try:
                raw = gzip.decompress(raw)
            except Exception:
                pass
        return raw


def _fetch_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 14.0,
) -> Any:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    hdrs = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
        "Accept-Encoding": "gzip, identity",
    }
    if body is not None:
        hdrs["Content-Type"] = "application/json"
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        enc = (resp.headers.get("Content-Encoding") or "").lower()
        if "gzip" in enc or raw[:2] == b"\x1f\x8b":
            try:
                raw = gzip.decompress(raw)
            except Exception:
                pass
        return json.loads(raw.decode("utf-8", errors="replace"))


def _days_until(iso_str: str | None) -> float | None:
    if not iso_str:
        return None
    raw = str(iso_str).strip()
    if not raw:
        return None
    try:
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        target = dt.datetime.fromisoformat(raw)
        if target.tzinfo is None:
            target = target.replace(tzinfo=dt.timezone.utc)
        return round(max(0.0, (target - dt.datetime.now(dt.timezone.utc)).total_seconds() / 86400.0), 1)
    except ValueError:
        return None


# ===========================================================================
# ENGINE 1: Live Prediction Market Arbitrage & L2 Orderbook Slippage
# ===========================================================================

def _safe_json_list(val: Any) -> list[Any]:
    if isinstance(val, list):
        return val
    if isinstance(val, str) and val.strip():
        try:
            parsed = json.loads(val)
            return parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            return []
    return []


def _compute_polymarket_vwap_1k(token_id: str) -> dict[str, Any] | None:
    if not token_id:
        return None
    try:
        book = _fetch_json(f"https://clob.polymarket.com/book?token_id={urllib.parse.quote(token_id)}", timeout=6.0)
        asks = sorted(
            [(float(a["price"]), float(a["size"])) for a in (book.get("asks") or []) if _to_float(a.get("price")) and _to_float(a.get("size"))],
            key=lambda x: x[0],
        )
        bids = sorted(
            [(float(b["price"]), float(b["size"])) for b in (book.get("bids") or []) if _to_float(b.get("price")) and _to_float(b.get("size"))],
            key=lambda x: x[0],
            reverse=True,
        )
        if not asks:
            return None
        best_ask = asks[0][0]
        best_bid = bids[0][0] if bids else None
        remaining_usd = 1000.0
        spent_usd = 0.0
        shares = 0.0
        for px, sz in asks:
            if px <= 0:
                continue
            lvl_usd = px * sz
            take_usd = min(remaining_usd, lvl_usd)
            spent_usd += take_usd
            shares += take_usd / px
            remaining_usd -= take_usd
            if remaining_usd <= 1e-6:
                break
        vwap = (spent_usd / shares) if shares > 0 else best_ask
        slippage_bps = round(max(0.0, (vwap - best_ask) * 10000.0), 1)
        return {
            "best_bid": round(best_bid, 4) if best_bid is not None else None,
            "best_ask": round(best_ask, 4),
            "vwap_buy_1000_usd": round(vwap, 4),
            "fill_depth_usd": round(spent_usd, 2),
            "slippage_1000_usd_bps": slippage_bps,
        }
    except Exception:
        return None


def _pull_live_polymarket(limit_events: int = 80) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    events: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for lim, off in ((50, 0), (max(10, limit_events - 50), 50)):
        try:
            page = _fetch_json(
                f"https://gamma-api.polymarket.com/events?active=true&closed=false&limit={lim}&offset={off}&order=volume24hr&ascending=false"
            )
            if isinstance(page, list):
                for ev in page:
                    eid = str(ev.get("id") or "")
                    if eid and eid not in seen_ids:
                        seen_ids.add(eid)
                        events.append(ev)
        except Exception:
            continue

    contracts: list[dict[str, Any]] = []
    basket_spreads: list[dict[str, Any]] = []
    for ev in events:
        ev_id = str(ev.get("id") or "")
        ev_title = str(ev.get("title") or "").strip()
        slug = str(ev.get("slug") or "")
        markets = [m for m in (ev.get("markets") or []) if isinstance(m, dict) and m.get("active") is not False and not m.get("closed")]
        neg_risk_legs: list[dict[str, Any]] = []

        for m in markets:
            outcomes = [str(x) for x in _safe_json_list(m.get("outcomes"))]
            prices = [_to_float(x) for x in _safe_json_list(m.get("outcomePrices"))]
            clob_ids = [str(x) for x in _safe_json_list(m.get("clobTokenIds"))]
            if len(outcomes) < 2 or len(prices) < 2 or prices[0] is None or prices[1] is None:
                continue
            yes_mid = float(prices[0])
            best_bid = _to_float(m.get("bestBid"))
            best_ask = _to_float(m.get("bestAsk"))
            yes_ask = best_ask if (best_ask is not None and 0 < best_ask <= 1.0) else yes_mid
            no_ask = (1.0 - best_bid) if (best_bid is not None and 0 <= best_bid < 1.0) else float(prices[1])
            vol24 = _to_float(m.get("volume24hr")) or _to_float(m.get("volume")) or 0.0
            liq = _to_float(m.get("liquidityNum")) or _to_float(m.get("liquidity")) or 0.0
            q = str(m.get("question") or ev_title).strip()
            label = str(m.get("groupItemTitle") or outcomes[0]).strip()
            rec = {
                "venue": "Polymarket",
                "event_id": ev_id,
                "ticker": str(m.get("id") or ""),
                "event_title": ev_title,
                "question": q,
                "outcome_label": label,
                "yes_mid": round(yes_mid, 4),
                "yes_ask": round(yes_ask, 4),
                "no_ask": round(no_ask, 4),
                "volume_24h_usd": round(vol24, 2),
                "liquidity_usd": round(liq, 2),
                "days_to_expiry": _days_until(m.get("endDate") or ev.get("endDate")),
                "clob_yes_token_id": clob_ids[0] if clob_ids else "",
                "url": f"https://polymarket.com/event/{slug}" if slug else "https://polymarket.com",
            }
            contracts.append(rec)
            if ev.get("negRisk") and 0.001 <= yes_mid <= 0.995:
                neg_risk_legs.append(rec)

        if len(neg_risk_legs) >= 3:
            sum_yes = sum(x["yes_mid"] for x in neg_risk_legs)
            edge_bps = round(abs(1.0 - sum_yes) * 10000.0, 1)
            if 15.0 <= edge_bps <= 900.0:
                direction = "Buy All YES Basket (<1.00)" if sum_yes < 1.0 else "Mint & Sell Overround Basket (>1.00)"
                basket_spreads.append(
                    {
                        "signal_type": "polymarket_negrisk_basket",
                        "title": ev_title,
                        "strategy": direction,
                        "legs_count": len(neg_risk_legs),
                        "basket_sum_prob": round(sum_yes, 4),
                        "edge_bps": edge_bps,
                        "volume_24h_usd": round(sum(x["volume_24h_usd"] for x in neg_risk_legs), 2),
                        "url": neg_risk_legs[0]["url"],
                    }
                )
    return contracts, basket_spreads


def _pull_live_kalshi() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    urls = [
        "https://api.elections.kalshi.com/trade-api/v2/markets?status=open&limit=100&mve_filter=exclude",
        "https://api.elections.kalshi.com/trade-api/v2/events?status=open&with_nested_markets=true&limit=40",
    ]
    for u in urls:
        try:
            data = _fetch_json(u, timeout=12.0)
            raw_markets: list[tuple[dict[str, Any], str]] = []
            if "markets" in data and isinstance(data["markets"], list):
                raw_markets = [(m, str(m.get("title") or "")) for m in data["markets"] if isinstance(m, dict)]
            elif "events" in data and isinstance(data["events"], list):
                for ev in data["events"]:
                    if isinstance(ev, dict):
                        et = str(ev.get("title") or "")
                        for m in ev.get("markets") or []:
                            if isinstance(m, dict):
                                raw_markets.append((m, et))
            for m, ev_title in raw_markets:
                tkr = str(m.get("ticker") or "").strip()
                if not tkr or tkr in seen or tkr.startswith("KXMVESPORTS"):
                    continue
                yb = _to_float(m.get("yes_bid_dollars"))
                ya = _to_float(m.get("yes_ask_dollars"))
                na = _to_float(m.get("no_ask_dollars"))
                if yb is None and m.get("yes_bid") is not None:
                    yb = (_to_float(m.get("yes_bid")) or 0.0) / 100.0
                if ya is None and m.get("yes_ask") is not None:
                    ya = (_to_float(m.get("yes_ask")) or 0.0) / 100.0
                if na is None and m.get("no_ask") is not None:
                    na = (_to_float(m.get("no_ask")) or 0.0) / 100.0
                mid = ((yb + ya) / 2.0) if (yb is not None and ya is not None and ya > 0) else (ya or yb)
                if mid is None or not (0.005 <= mid <= 0.995):
                    continue
                vol = _to_float(m.get("volume_24h_fp")) or _to_float(m.get("volume_24h")) or _to_float(m.get("volume")) or 0.0
                liq = _to_float(m.get("liquidity_dollars")) or _to_float(m.get("open_interest")) or 0.0
                seen.add(tkr)
                out.append(
                    {
                        "venue": "Kalshi",
                        "event_id": str(m.get("event_ticker") or tkr),
                        "ticker": tkr,
                        "event_title": ev_title or str(m.get("title") or tkr),
                        "question": str(m.get("title") or ev_title or tkr),
                        "outcome_label": str(m.get("yes_sub_title") or m.get("subtitle") or "YES"),
                        "yes_mid": round(float(mid), 4),
                        "yes_ask": round(float(ya if ya is not None else mid), 4),
                        "no_ask": round(float(na if na is not None else (1.0 - mid)), 4),
                        "volume_24h_usd": round(float(vol), 2),
                        "liquidity_usd": round(float(liq), 2),
                        "days_to_expiry": _days_until(m.get("close_time") or m.get("expiration_time")),
                        "url": f"https://kalshi.com/markets/{tkr.split('-')[0].lower()}",
                    }
                )
        except Exception:
            continue
    return out


def _toks(c: dict[str, Any]) -> set[str]:
    blob = f"{c.get('event_title', '')} {c.get('question', '')} {c.get('outcome_label', '')}".lower()
    return {t for t in re.findall(r"[a-z0-9]+", blob) if len(t) >= 2 and t not in STOPWORDS}


def live_scan_prediction_markets(
    mode: str = "all",
    search_query: str = "",
    max_results: int = 25,
    include_orderbook_depth: bool = True,
) -> dict[str, Any]:
    cap = max(1, min(int(max_results), 250))
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f_pm = pool.submit(_pull_live_polymarket, 80)
        f_ka = pool.submit(_pull_live_kalshi)
        pm_all, baskets = f_pm.result()
        ka_all = f_ka.result()

    q_low = search_query.strip().lower()
    if q_low:
        q_terms = [w for w in re.findall(r"[a-z0-9]+", q_low) if w]
        def _matches(item: dict[str, Any]) -> bool:
            hay = json.dumps(item, ensure_ascii=False).lower()
            return all(w in hay for w in q_terms)
        pm_filtered = [c for c in pm_all if _matches(c)]
        ka_filtered = [c for c in ka_all if _matches(c)]
        baskets = [b for b in baskets if _matches(b)]
    else:
        pm_filtered = pm_all
        ka_filtered = ka_all

    # Cross-venue arbitrage & divergence matching
    cross_arb: list[dict[str, Any]] = []
    pm_liquid = sorted(pm_filtered, key=lambda x: x["volume_24h_usd"], reverse=True)[:120]
    ka_liquid = sorted(ka_filtered, key=lambda x: x["volume_24h_usd"], reverse=True)[:120]
    ka_indexed = [(k, _toks(k)) for k in ka_liquid]

    for pm in pm_liquid:
        pt = _toks(pm)
        if len(pt) < 3:
            continue
        best_ka = None
        best_j = 0.0
        for ka, kt in ka_indexed:
            inter = pt & kt
            if len(inter) < 3:
                continue
            p_nums = {x for x in pt if x.isdigit()}
            k_nums = {x for x in kt if x.isdigit()}
            if p_nums and k_nums and not (p_nums & k_nums):
                continue
            j = len(inter) / max(1, len(pt | kt))
            if j > best_j:
                best_j = j
                best_ka = ka
        if best_ka is not None and best_j >= 0.40:
            lock_1 = pm["yes_ask"] + best_ka["no_ask"]
            lock_2 = best_ka["yes_ask"] + pm["no_ask"]
            min_cost = min(lock_1, lock_2)
            lock_bps = round((1.0 - min_cost) * 10000.0, 1)
            div_bps = round(abs(pm["yes_mid"] - best_ka["yes_mid"]) * 10000.0, 1)
            if div_bps >= 30.0 or lock_bps > 0:
                cross_arb.append(
                    {
                        "signal_type": "cross_venue_polymarket_vs_kalshi",
                        "title": pm["question"],
                        "polymarket_ticker": pm["ticker"],
                        "kalshi_ticker": best_ka["ticker"],
                        "polymarket_yes_mid": pm["yes_mid"],
                        "kalshi_yes_mid": best_ka["yes_mid"],
                        "best_lock_cost": round(min_cost, 4),
                        "executable_lock_edge_bps": lock_bps,
                        "mid_divergence_bps": div_bps,
                        "recommended_legs": (
                            f"Buy Polymarket YES ({pm['yes_ask']}) + Buy Kalshi NO ({best_ka['no_ask']})"
                            if lock_1 <= lock_2
                            else f"Buy Kalshi YES ({best_ka['yes_ask']}) + Buy Polymarket NO ({pm['no_ask']})"
                        ),
                        "polymarket_url": pm["url"],
                        "kalshi_url": best_ka["url"],
                    }
                )

    cross_arb.sort(key=lambda x: (x["executable_lock_edge_bps"], x["mid_divergence_bps"]), reverse=True)
    baskets.sort(key=lambda x: x["edge_bps"], reverse=True)

    # Near-expiry high-probability yield bonds (92% - 99.2% YES, <= 21 days to expiry)
    yield_bonds: list[dict[str, Any]] = []
    for c in pm_filtered + ka_filtered:
        dte = c.get("days_to_expiry")
        ask = c.get("yes_ask") or c.get("yes_mid") or 1.0
        if dte is not None and 0.3 <= dte <= 21.0 and 0.92 <= ask <= 0.992 and c["volume_24h_usd"] >= 1000:
            gross_ret = (1.0 - ask) / ask
            ann_apr = round(gross_ret * (365.0 / max(0.5, dte)) * 100.0, 2)
            yield_bonds.append(
                {
                    "signal_type": "near_expiry_yield_bond",
                    "venue": c["venue"],
                    "ticker": c["ticker"],
                    "question": c["question"],
                    "outcome_label": c["outcome_label"],
                    "entry_yes_ask": ask,
                    "days_to_expiry": dte,
                    "implied_annualized_apr_pct": min(ann_apr, 999.0),
                    "volume_24h_usd": c["volume_24h_usd"],
                    "url": c["url"],
                }
            )
    yield_bonds.sort(key=lambda x: x["implied_annualized_apr_pct"], reverse=True)

    top_markets = sorted(pm_filtered + ka_filtered, key=lambda x: x["volume_24h_usd"], reverse=True)[:cap]
    if include_orderbook_depth:
        pm_top_for_clob = [m for m in top_markets if m["venue"] == "Polymarket" and m.get("clob_yes_token_id")][:8]
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            books = list(pool.map(lambda m: _compute_polymarket_vwap_1k(m["clob_yes_token_id"]), pm_top_for_clob))
        for m, bk in zip(pm_top_for_clob, books):
            if bk is not None:
                m["l2_orderbook_1k_vwap"] = bk

    out: dict[str, Any] = {
        "captured_at_utc": _utc_now(),
        "total_polymarket_scanned": len(pm_all),
        "total_kalshi_scanned": len(ka_all),
    }
    if mode in ("all", "arbitrage"):
        out["cross_venue_arbitrage"] = cross_arb[:cap]
        out["negrisk_basket_spreads"] = baskets[:cap]
    if mode in ("all", "yield_bonds"):
        out["near_expiry_yield_bonds"] = yield_bonds[:cap]
    if mode in ("all", "markets"):
        out["top_liquid_markets"] = top_markets
    return out


# ===========================================================================
# ENGINE 2: Live Cross-Venue Crypto Perp Funding-Rate Carry Arbitrage
# ===========================================================================

def _canon_sym(raw: str) -> str:
    s = raw.upper().strip()
    for pfx in ("1000", "K"):
        if s.startswith(pfx) and len(s) > len(pfx) + 2 and s[len(pfx):].isalpha():
            return s[len(pfx):]
    if s == "XBT":
        return "BTC"
    return s


def _live_hl_perps() -> list[dict[str, Any]]:
    data = _fetch_json("https://api.hyperliquid.xyz/info", method="POST", payload={"type": "metaAndAssetCtxs"})
    if not isinstance(data, list) or len(data) < 2:
        return []
    universe = (data[0] or {}).get("universe") or []
    ctxs = data[1] or []
    out: list[dict[str, Any]] = []
    for meta, ctx in zip(universe, ctxs):
        if not isinstance(meta, dict) or not isinstance(ctx, dict) or meta.get("isDelisted"):
            continue
        raw_sym = str(meta.get("name") or "").strip()
        f1h = _to_float(ctx.get("funding"))
        px = _to_float(ctx.get("markPx")) or _to_float(ctx.get("oraclePx"))
        oi = _to_float(ctx.get("openInterest"))
        vol = _to_float(ctx.get("dayNtlVlm")) or 0.0
        if not raw_sym or f1h is None or px is None or px <= 0 or oi is None:
            continue
        out.append(
            {
                "venue": "Hyperliquid",
                "symbol": _canon_sym(raw_sym),
                "raw_symbol": raw_sym,
                "mark_price_usd": round(px, 6),
                "hourly_funding_rate": f1h,
                "apr_pct": round(f1h * HOURS_PER_YEAR * 100.0, 2),
                "oi_usd": round(oi * px, 2),
                "volume_24h_usd": round(vol, 2),
            }
        )
    return out


def _live_kraken_perps() -> list[dict[str, Any]]:
    data = _fetch_json("https://futures.kraken.com/derivatives/api/v3/tickers")
    out: list[dict[str, Any]] = []
    for t in (data.get("tickers") if isinstance(data, dict) else []) or []:
        if not isinstance(t, dict):
            continue
        raw_sym = str(t.get("symbol") or "").strip()
        if not raw_sym.startswith("PF_") or t.get("suspended") is True:
            continue
        pair = str(t.get("pair") or "")
        base = pair.split(":")[0] if ":" in pair else raw_sym[3:-3]
        f1h = _to_float(t.get("relativeFundingRate"))
        px = _to_float(t.get("markPrice")) or _to_float(t.get("indexPrice"))
        oi = _to_float(t.get("openInterest"))
        vol = _to_float(t.get("volumeQuote")) or 0.0
        if not base or f1h is None or px is None or px <= 0 or oi is None:
            continue
        out.append(
            {
                "venue": "Kraken Futures",
                "symbol": _canon_sym(base),
                "raw_symbol": raw_sym,
                "mark_price_usd": round(px, 6),
                "hourly_funding_rate": f1h,
                "apr_pct": round(f1h * HOURS_PER_YEAR * 100.0, 2),
                "oi_usd": round(oi * px, 2),
                "volume_24h_usd": round(vol, 2),
            }
        )
    return out


def _live_dydx_perps() -> list[dict[str, Any]]:
    data = _fetch_json("https://indexer.dydx.trade/v4/perpetualMarkets")
    markets = (data.get("markets") if isinstance(data, dict) else {}) or {}
    out: list[dict[str, Any]] = []
    for tkr, m in markets.items():
        if not isinstance(m, dict) or str(m.get("status") or "").upper() != "ACTIVE":
            continue
        raw_sym = str(m.get("ticker") or tkr).strip()
        if not raw_sym.endswith("-USD"):
            continue
        f1h = _to_float(m.get("nextFundingRate"))
        px = _to_float(m.get("oraclePrice"))
        oi = _to_float(m.get("openInterest"))
        vol = _to_float(m.get("volume24H")) or 0.0
        if f1h is None or px is None or px <= 0 or oi is None:
            continue
        out.append(
            {
                "venue": "dYdX v4",
                "symbol": _canon_sym(raw_sym[:-4]),
                "raw_symbol": raw_sym,
                "mark_price_usd": round(px, 6),
                "hourly_funding_rate": f1h,
                "apr_pct": round(f1h * HOURS_PER_YEAR * 100.0, 2),
                "oi_usd": round(oi * px, 2),
                "volume_24h_usd": round(vol, 2),
            }
        )
    return out


def live_scan_crypto_funding_carry(
    min_net_apr_pct: float = 5.0,
    min_oi_usd: float = 75000.0,
    notional_usd: float = 10000.0,
    symbol_filter: str = "",
    max_results: int = 25,
) -> dict[str, Any]:
    cap = max(1, min(int(max_results), 250))
    sym_set = {s.strip().upper() for s in symbol_filter.split(",") if s.strip()} if symbol_filter.strip() else set()

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        f_hl = pool.submit(_live_hl_perps)
        f_kr = pool.submit(_live_kraken_perps)
        f_dy = pool.submit(_live_dydx_perps)
        hl = f_hl.result()
        kr = f_kr.result()
        dy = f_dy.result()

    by_symbol: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for leg in hl + kr + dy:
        if leg["oi_usd"] < float(min_oi_usd) or abs(leg["apr_pct"]) > 500.0:
            continue
        if sym_set and leg["symbol"] not in sym_set:
            continue
        prev = by_symbol[leg["symbol"]].get(leg["venue"])
        if prev is None or leg["oi_usd"] > prev["oi_usd"]:
            by_symbol[leg["symbol"]][leg["venue"]] = leg

    spreads: list[dict[str, Any]] = []
    for sym, vmap in by_symbol.items():
        if len(vmap) < 2:
            continue
        legs = list(vmap.values())
        best: dict[str, Any] | None = None
        for s_leg in legs:
            for l_leg in legs:
                if s_leg["venue"] == l_leg["venue"]:
                    continue
                gross = round(s_leg["apr_pct"] - l_leg["apr_pct"], 2)
                net = round(gross - ANNUALIZED_EXEC_FEE_DRAG_PCT, 2)
                if net < float(min_net_apr_pct):
                    continue
                cand = {
                    "symbol": sym,
                    "short_venue": s_leg["venue"],
                    "long_venue": l_leg["venue"],
                    "short_raw_symbol": s_leg["raw_symbol"],
                    "long_raw_symbol": l_leg["raw_symbol"],
                    "short_apr_pct": s_leg["apr_pct"],
                    "long_apr_pct": l_leg["apr_pct"],
                    "gross_spread_apr_pct": gross,
                    "net_spread_apr_pct": net,
                    "min_leg_oi_usd": round(min(s_leg["oi_usd"], l_leg["oi_usd"]), 2),
                    "mark_price_usd": s_leg["mark_price_usd"],
                    "notional_usd": round(float(notional_usd), 2),
                    "est_daily_yield_usd": round(float(notional_usd) * (net / 100.0) / 365.0, 2),
                    "est_monthly_yield_usd": round(float(notional_usd) * (net / 100.0) / 12.0, 2),
                    "est_annual_yield_usd": round(float(notional_usd) * (net / 100.0), 2),
                }
                if best is None or cand["net_spread_apr_pct"] > best["net_spread_apr_pct"]:
                    best = cand
        if best is not None:
            spreads.append(best)

    spreads.sort(key=lambda r: (r["net_spread_apr_pct"], r["min_leg_oi_usd"]), reverse=True)
    return {
        "captured_at_utc": _utc_now(),
        "venues_scanned": {
            "Hyperliquid": len(hl),
            "Kraken Futures": len(kr),
            "dYdX v4": len(dy),
        },
        "total_perp_markets_scanned": len(hl) + len(kr) + len(dy),
        "carry_opportunities_returned": min(len(spreads), cap),
        "items": spreads[:cap],
    }


# ===========================================================================
# ENGINE 3: Live Shopify DTC Store Lead & Tech Stack Enricher
# ===========================================================================

CURATED_SHOPIFY_SEEDS: dict[str, list[str]] = {
    "skincare": ["cocokind.com", "versedskin.com", "oseamalibu.com", "summerfridays.com", "byoma.com", " saltair.com"],
    "beauty": ["glossier.com", "iliabeauty.com", "kosas.com", "saiehello.com", "tower28beauty.com"],
    "coffee": ["chamberlaincoffee.com", "intelligentsia.com", "onyxcoffeelab.com", "vervecoffee.com", "deathwishcoffee.com"],
    "beverage": ["drinkolipop.com", "drinkpoppi.com", "athleticbrewing.com", "liquiddeath.com", "drinkag1.com"],
    "supplements": ["maryruthorganics.com", "TransparentLabs.com", "ghostlifestyle.com", "bloomnu.com"],
    "apparel": ["gymshark.com", "vuoriclothing.com", "allbirds.com", "cutsclothing.com", "chubbiesshorts.com"],
    "home": ["brooklinen.com", "ourplace.com", "fellowproducts.com", "carawayhome.com"],
    "pets": ["wildone.com", "thefarmersdog.com", "fablepets.com", "openfarmpet.com"],
}

TECH_SIGNATURES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Shopify Plus", ("shopify.plus", "checkout.shopifycs", "shopify-plus")),
    ("Klaviyo", ("klaviyo.com", "static.klaviyo.com", "_learnq")),
    ("Attentive", ("attn.tv", "attentivemobile.com")),
    ("Postscript", ("postscript.io", "sdk.postscript.io")),
    ("Recharge", ("rechargeapps.com", "rechargestatic.com")),
    ("Gorgias", ("gorgias.chat", "gorgias.io")),
    ("Zendesk", ("zdassets.com", "zendesk.com")),
    ("Yotpo", ("yotpo.com", "staticw2.yotpo.com")),
    ("Okendo", ("okendo.io", "d3hw6dc1ow8pp2.cloudfront.net")),
    ("Judge.me", ("judge.me", "judgeme")),
    ("Meta Pixel", ("connect.facebook.net", "fbevents.js", "fbq(")),
    ("TikTok Pixel", ("analytics.tiktok.com", "ttq.load")),
    ("Google Tag Manager", ("googletagmanager.com/gtm.js", "gtag(")),
    ("Triple Whale", ("triplewhale.com", "config-security.com")),
    ("Elevar", ("getelevar.com",)),
    ("Affirm", ("affirm.com/js",)),
    ("Klarna", ("klarna.com", "klarnaservices.com")),
    ("Afterpay", ("afterpay.com", "static.afterpay.com")),
    ("Loop Returns", ("loopreturns.com",)),
    ("OneTrust", ("onetrust.com", "cookielaw.org")),
)

EMAIL_RE = re.compile(r"\b([a-zA-Z0-9._%+-]{2,48}@[a-zA-Z0-9.-]{2,120}\.[a-zA-Z]{2,10})\b")
BAD_EMAIL_DOMAINS = frozenset({"sentry.io", "shopify.com", "myshopify.com", "example.com", "w3.org", "schema.org", "klaviyo.com"})
SOCIAL_RES: dict[str, re.Pattern[str]] = {
    "instagram": re.compile(r"https?://(?:www\.)?instagram\.com/([a-zA-Z0-9._]{2,40})", re.I),
    "tiktok": re.compile(r"https?://(?:www\.)?tiktok\.com/@([a-zA-Z0-9._]{2,40})", re.I),
    "youtube": re.compile(r"https?://(?:www\.)?youtube\.com/(@[a-zA-Z0-9._-]{2,50})", re.I),
    "linkedin": re.compile(r"https?://(?:www\.)?linkedin\.com/company/([a-zA-Z0-9._-]{2,60})", re.I),
    "x_twitter": re.compile(r"https?://(?:www\.)?(?:x|twitter)\.com/([a-zA-Z0-9_]{2,30})", re.I),
}


def _clean_domain(raw: str) -> str:
    d = raw.strip().lower()
    d = re.sub(r"^https?://", "", d).split("/")[0].strip()
    if d.startswith("www."):
        d = d[4:]
    return d


def _enrich_single_shopify_domain(domain: str) -> dict[str, Any] | None:
    d = _clean_domain(domain)
    if not d or "." not in d:
        return None
    base_url = f"https://{d}"
    html_text = ""
    try:
        html_text = _http_get_bytes(base_url, timeout=9.0).decode("utf-8", errors="ignore")
    except Exception:
        try:
            html_text = _http_get_bytes(f"https://www.{d}", timeout=9.0).decode("utf-8", errors="ignore")
        except Exception:
            return None

    low_html = html_text.lower()
    detected_tech: list[str] = ["Shopify"] if ("cdn.shopify.com" in low_html or "shopify.theme" in low_html) else []
    for name, needles in TECH_SIGNATURES:
        if any(n in low_html for n in needles):
            detected_tech.append(name)

    emails: list[str] = []
    for sub_path in ("", "/pages/contact", "/policies/privacy-policy"):
        blob = html_text if sub_path == "" else ""
        if sub_path and len(emails) < 2:
            try:
                blob = _http_get_bytes(base_url + sub_path, timeout=5.0).decode("utf-8", errors="ignore")
            except Exception:
                blob = ""
        for m in EMAIL_RE.findall(blob):
            em = m.strip().lower()
            edom = em.split("@", 1)[1]
            if edom in BAD_EMAIL_DOMAINS or any(em.endswith(ext) for ext in (".png", ".jpg", ".webp", ".js", ".css", ".svg")):
                continue
            if em not in emails:
                emails.append(em)

    socials: dict[str, str] = {}
    for platform, pat in SOCIAL_RES.items():
        m = pat.search(html_text)
        if m:
            socials[platform] = m.group(0)

    sku_count = 0
    prices: list[float] = []
    brand = d.split(".")[0].capitalize()
    try:
        prod_json = _fetch_json(f"{base_url}/products.json?limit=50", timeout=7.0)
        products = prod_json.get("products") if isinstance(prod_json, dict) else []
        if isinstance(products, list) and products:
            sku_count = len(products)
            if products[0].get("vendor"):
                brand = str(products[0]["vendor"]).strip()
            for prod in products:
                for v in prod.get("variants") or []:
                    px = _to_float(v.get("price"))
                    if px and px > 0:
                        prices.append(px)
    except Exception:
        pass

    title_m = re.search(r"<title[^>]*>([^<]{1,120})</title>", html_text, re.I)
    page_title = title_m.group(1).strip() if title_m else brand

    return {
        "domain": d,
        "brand_name": brand,
        "page_title": page_title,
        "verified_emails": emails[:5],
        "social_profiles": socials,
        "detected_tech_stack": detected_tech,
        "sampled_sku_count": sku_count,
        "median_price_usd": round(statistics.median(prices), 2) if prices else None,
        "price_range_usd": [round(min(prices), 2), round(max(prices), 2)] if prices else None,
    }


def live_enrich_shopify_b2b_leads(
    niche_keyword: str = "skincare",
    domains: list[str] | None = None,
    required_tech: list[str] | None = None,
    max_leads: int = 10,
) -> dict[str, Any]:
    cap = max(1, min(int(max_leads), 40))
    target_domains: list[str] = []
    if domains:
        for d in domains:
            cd = _clean_domain(d)
            if cd and cd not in target_domains:
                target_domains.append(cd)
    else:
        kw = niche_keyword.strip().lower()
        matched_seeds: list[str] = []
        for cat, seeds in CURATED_SHOPIFY_SEEDS.items():
            if kw in cat or cat in kw:
                matched_seeds.extend(seeds)
        if not matched_seeds:
            for seeds in CURATED_SHOPIFY_SEEDS.values():
                matched_seeds.extend(seeds[:2])
        for d in matched_seeds:
            cd = _clean_domain(d)
            if cd and cd not in target_domains:
                target_domains.append(cd)

    target_domains = target_domains[: max(cap + 4, 8)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        enriched = [r for r in pool.map(_enrich_single_shopify_domain, target_domains) if r is not None]

    if required_tech:
        req_low = [t.strip().lower() for t in required_tech if t.strip()]
        enriched = [
            row
            for row in enriched
            if all(any(req in det.lower() for det in row["detected_tech_stack"]) for req in req_low)
        ]

    return {
        "captured_at_utc": _utc_now(),
        "requested_niche": niche_keyword,
        "domains_inspected": len(target_domains),
        "leads_returned": min(len(enriched), cap),
        "items": enriched[:cap],
    }


# ===========================================================================
# ENGINE 4: Live SEC EDGAR Filings, Form 4 Insider Trades & US-GAAP XBRL
# ===========================================================================

FAST_CIK_MAP: dict[str, tuple[str, str]] = {
    "NVDA": ("0001045810", "NVIDIA CORP"),
    "AAPL": ("0000320193", "Apple Inc."),
    "MSFT": ("0000789019", "MICROSOFT CORP"),
    "AMZN": ("0001018724", "AMAZON COM INC"),
    "GOOGL": ("0001652044", "Alphabet Inc."),
    "GOOG": ("0001652044", "Alphabet Inc."),
    "META": ("0001326801", "Meta Platforms, Inc."),
    "TSLA": ("0001318605", "Tesla, Inc."),
    "AVGO": ("0001730168", "Broadcom Inc."),
    "PLTR": ("0001321655", "Palantir Technologies Inc."),
    "AMD": ("0000002488", "ADVANCED MICRO DEVICES INC"),
    "NFLX": ("0001065280", "NETFLIX INC"),
    "JPM": ("0000019617", "JPMORGAN CHASE & CO"),
    "COIN": ("0001679788", "Coinbase Global, Inc."),
    "MSTR": ("0001050446", "MICROSTRATEGY Inc"),
    "MU": ("0000723125", "MICRON TECHNOLOGY INC"),
    "SNDK": ("0002023554", "Sandisk Corp"),
    "INTC": ("0000050863", "INTEL CORP"),
    "ORCL": ("0001341439", "ORACLE CORP"),
    "CRM": ("0001108524", "Salesforce, Inc."),
    "UBER": ("0001543151", "Uber Technologies, Inc."),
    "HOOD": ("0001783879", "Robinhood Markets, Inc."),
}
_SEC_DIR_CACHE: dict[str, tuple[str, str]] | None = None


def _resolve_sec_cik(symbol_or_cik: str) -> tuple[str, str] | None:
    global _SEC_DIR_CACHE
    s = symbol_or_cik.strip().upper()
    if s.isdigit():
        return s.zfill(10), f"CIK-{s.zfill(10)}"
    if s in FAST_CIK_MAP:
        return FAST_CIK_MAP[s]
    if _SEC_DIR_CACHE is None:
        try:
            raw = _fetch_json("https://www.sec.gov/files/company_tickers.json", headers={"User-Agent": SEC_USER_AGENT})
            mapping: dict[str, tuple[str, str]] = {}
            for row in (raw.values() if isinstance(raw, dict) else []):
                if isinstance(row, dict) and row.get("ticker") and row.get("cik_str") is not None:
                    mapping[str(row["ticker"]).upper()] = (str(row["cik_str"]).zfill(10), str(row.get("title") or ""))
            _SEC_DIR_CACHE = mapping
        except Exception:
            _SEC_DIR_CACHE = {}
    return _SEC_DIR_CACHE.get(s)


def _extract_latest_xbrl_metric(facts_us_gaap: dict[str, Any], tags: tuple[str, ...], unit_pref: str = "USD") -> dict[str, Any] | None:
    best: dict[str, Any] | None = None
    for tag in tags:
        node = facts_us_gaap.get(tag)
        if not isinstance(node, dict):
            continue
        units = node.get("units") or {}
        series = units.get(unit_pref) or (next(iter(units.values())) if units else [])
        valid = [r for r in series if isinstance(r, dict) and r.get("val") is not None and r.get("end")]
        if not valid:
            continue
        valid.sort(key=lambda r: (str(r.get("end") or ""), str(r.get("filed") or "")), reverse=True)
        top = valid[0]
        cand = {
            "tag": f"us-gaap:{tag}",
            "value": top["val"],
            "period_end": str(top.get("end") or ""),
            "form": top.get("form"),
            "fiscal_period": top.get("fp"),
            "filed": str(top.get("filed") or ""),
        }
        if best is None or (cand["period_end"], cand["filed"]) > (best["period_end"], best["filed"]):
            best = cand
    return best


def _parse_single_form4_xml(xml_text: str, filing_date: str, filing_url: str) -> dict[str, Any] | None:
    if "<ownershipDocument" not in xml_text:
        return None
    try:
        root = ET.fromstring(xml_text.strip())
        for el in root.iter():
            if "}" in el.tag:
                el.tag = el.tag.split("}", 1)[1]
    except Exception:
        return None

    def _txt(node: ET.Element | None, p: str) -> str:
        f = node.find(p) if node is not None else None
        return f.text.strip() if (f is not None and f.text) else ""

    owners = [_txt(ro, "reportingOwnerId/rptOwnerName") for ro in root.findall("reportingOwner")]
    titles = [_txt(ro, "reportingOwnerRelationship/officerTitle") for ro in root.findall("reportingOwner")]
    aff_10b5_1 = _txt(root, "aff10b5One").lower() in ("1", "true", "yes")
    footnotes = " ".join((fn.text or "") for fn in root.findall(".//footnotes/footnote")).lower()
    is_10b5_1 = aff_10b5_1 or ("10b5-1" in footnotes)

    txs: list[dict[str, Any]] = []
    for tx in root.findall(".//nonDerivativeTable/nonDerivativeTransaction"):
        code = _txt(tx, "transactionCoding/transactionCode").upper()
        shares = _to_float(_txt(tx, "transactionAmounts/transactionShares/value"))
        price = _to_float(_txt(tx, "transactionAmounts/transactionPricePerShare/value"))
        acq_disp = _txt(tx, "transactionAmounts/transactionAcquiredDisposedCode/value").upper()
        if shares is not None:
            txs.append(
                {
                    "transaction_date": _txt(tx, "transactionDate/value") or filing_date,
                    "code": code,
                    "action": "BUY/ACQUIRE" if acq_disp == "A" else "SELL/DISPOSE",
                    "shares": shares,
                    "price_usd": price,
                    "notional_usd": round(shares * price, 2) if price is not None else None,
                }
            )

    return {
        "filing_date": filing_date,
        "reporting_owner": "; ".join([o for o in owners if o]) or "Insider",
        "officer_title": "; ".join([t for t in titles if t]) or "Director / Officer",
        "is_rule_10b5_1_planned": is_10b5_1,
        "transactions": txs,
        "filing_url": filing_url,
    }


def live_scan_sec_edgar(
    tickers: list[str] | None = None,
    form_types: list[str] | None = None,
    include_financials: bool = True,
    include_insider_signals: bool = True,
    max_filings_per_company: int = 8,
) -> dict[str, Any]:
    clean_tickers = [str(t).strip().upper() for t in (tickers or ["NVDA", "AAPL"]) if str(t).strip()][:8]
    wanted_forms = {str(f).strip().upper() for f in (form_types or ["10-K", "10-Q", "8-K", "4"]) if str(f).strip()}
    cap = max(1, min(int(max_filings_per_company), 25))
    sec_hdrs = {"User-Agent": SEC_USER_AGENT}

    companies_out: list[dict[str, Any]] = []
    for tkr in clean_tickers:
        resolved = _resolve_sec_cik(tkr)
        if not resolved:
            companies_out.append({"ticker": tkr, "error": "Ticker/CIK not found in SEC EDGAR directory."})
            continue
        cik10, company_name = resolved
        cik_int = str(int(cik10))
        comp_block: dict[str, Any] = {
            "ticker": tkr,
            "cik": cik10,
            "company_name": company_name,
            "recent_filings": [],
        }

        try:
            sub = _fetch_json(f"https://data.sec.gov/submissions/CIK{cik10}.json", headers=sec_hdrs, timeout=14.0)
            if sub.get("name"):
                comp_block["company_name"] = sub["name"]
            recent = (sub.get("filings") or {}).get("recent") or {}
            forms = recent.get("form") or []
            accs = recent.get("accessionNumber") or []
            f_dates = recent.get("filingDate") or []
            p_docs = recent.get("primaryDocument") or []
            items_col = recent.get("items") or []

            form4_xml_jobs: list[tuple[str, str, str]] = []
            for idx, fm in enumerate(forms):
                fm_up = str(fm or "").strip().upper()
                if wanted_forms and fm_up not in wanted_forms:
                    continue
                acc = str(accs[idx] if idx < len(accs) else "")
                pdoc = str(p_docs[idx] if idx < len(p_docs) else "")
                fdate = str(f_dates[idx] if idx < len(f_dates) else "")
                acc_nodash = acc.replace("-", "")
                doc_url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_nodash}/{pdoc}"
                if len(comp_block["recent_filings"]) < cap:
                    comp_block["recent_filings"].append(
                        {
                            "form": fm_up,
                            "filing_date": fdate,
                            "accession_number": acc,
                            "items": items_col[idx] if idx < len(items_col) else "",
                            "filing_url": doc_url,
                        }
                    )
                if include_insider_signals and fm_up in ("4", "4/A") and len(form4_xml_jobs) < 3:
                    raw_xml_name = pdoc.split("/")[-1]
                    if raw_xml_name.lower().endswith(".xml"):
                        xml_url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_nodash}/{raw_xml_name}"
                        form4_xml_jobs.append((xml_url, fdate, doc_url))

            if include_insider_signals and form4_xml_jobs:
                parsed_insiders: list[dict[str, Any]] = []
                for xml_url, fdate, doc_url in form4_xml_jobs:
                    time.sleep(0.14)  # Strict SEC <= 8 req/s compliance
                    try:
                        xml_str = _http_get_bytes(xml_url, headers=sec_hdrs, timeout=10.0).decode("utf-8", errors="replace")
                        p4 = _parse_single_form4_xml(xml_str, fdate, doc_url)
                        if p4:
                            parsed_insiders.append(p4)
                    except Exception:
                        continue
                comp_block["insider_form4_signals"] = parsed_insiders
        except Exception as exc:
            comp_block["submissions_warning"] = str(exc)

        if include_financials:
            time.sleep(0.14)
            try:
                facts = _fetch_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik10}.json", headers=sec_hdrs, timeout=16.0)
                gaap = (facts.get("facts") or {}).get("us-gaap") or {}
                comp_block["xbrl_financial_snapshot"] = {
                    "revenue": _extract_latest_xbrl_metric(
                        gaap,
                        ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"),
                    ),
                    "net_income": _extract_latest_xbrl_metric(gaap, ("NetIncomeLoss", "ProfitLoss")),
                    "operating_cash_flow": _extract_latest_xbrl_metric(
                        gaap, ("NetCashProvidedByUsedInOperatingActivities",)
                    ),
                    "cash_and_equivalents": _extract_latest_xbrl_metric(
                        gaap,
                        ("CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"),
                    ),
                    "long_term_debt": _extract_latest_xbrl_metric(
                        gaap, ("LongTermDebt", "LongTermDebtNoncurrent")
                    ),
                    "eps_diluted": _extract_latest_xbrl_metric(
                        gaap, ("EarningsPerShareDiluted",), unit_pref="USD/shares"
                    ),
                }
            except Exception as exc:
                comp_block["xbrl_warning"] = str(exc)

        companies_out.append(comp_block)

    return {
        "captured_at_utc": _utc_now(),
        "companies_returned": len(companies_out),
        "items": companies_out,
    }
