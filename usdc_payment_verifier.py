#!/usr/bin/env python3
"""Zero-dependency (Python 3.10+ stdlib) Base & Solana On-Chain USDC Payment Verifier.

Verifies direct USDC transfers to the Quant & B2B Intelligence Hub treasury wallets
without any third-party signup, API key registration, or middleman fee:

- Base Mainnet (Chain ID 8453):
  - Treasury: `0xfd2501C23988d964cEc7d6F73de5260Ade7f5513`
  - Official Circle Native USDC: `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913` (6 decimals)
- Solana Mainnet:
  - Treasury: `9tQL4dqZumquzXaESRVHtP6XV2XCmJn1s7rviEtLQ3b1`
  - Official Circle Native USDC Mint: `EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v` (6 decimals)

Pass Tiers (measured from confirmed on-chain block timestamp):
- >= 0.25 USDC : `48h_sprint_pass` (48 hours unlimited live MCP & CLI queries)
- >= 2.00 USDC : `30d_pro_agent_pass` (30 days unlimited live MCP & CLI queries)
- >= 9.00 USDC : `365d_institutional_desk_pass` (365 days unlimited live MCP & CLI queries)
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

BASE_CHAIN_ID = 8453
BASE_TREASURY = "0xfd2501C23988d964cEc7d6F73de5260Ade7f5513"
BASE_TREASURY_LOWER = BASE_TREASURY.lower()
BASE_TREASURY_TOPIC = "0x" + ("0" * 24) + BASE_TREASURY_LOWER[2:]
BASE_USDC_CONTRACT = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
BASE_USDC_LOWER = BASE_USDC_CONTRACT.lower()
ERC20_TRANSFER_TOPIC0 = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"

BASE_RPC_URLS = (
    "https://mainnet.base.org",
    "https://base-rpc.publicnode.com",
    "https://base.llamarpc.com",
)

SOLANA_TREASURY = "9tQL4dqZumquzXaESRVHtP6XV2XCmJn1s7rviEtLQ3b1"
SOLANA_USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"

SOLANA_RPC_URLS = (
    "https://api.mainnet-beta.solana.com",
    "https://solana-rpc.publicnode.com",
)

USDC_DECIMALS = 6
USDC_UNIT = 1_000_000

PASS_TIERS: tuple[tuple[int, str, int, str], ...] = (
    (9 * USDC_UNIT, "365d_institutional_desk_pass", 365 * 24 * 3600, "365-Day Institutional Desk Pass ($9.00+ USDC)"),
    (2 * USDC_UNIT, "30d_pro_agent_pass", 30 * 24 * 3600, "30-Day Pro Agent Pass ($2.00+ USDC)"),
    (250_000, "48h_sprint_pass", 48 * 3600, "48-Hour Live Sprint Pass ($0.25+ USDC)"),
)
MIN_RAW_USDC = 250_000  # 0.250000 USDC minimum (strictly rejects dust / address-poisoning transfers)

EVM_TX_RE = re.compile(r"^0x[0-9a-fA-F]{64}$")
SOL_SIG_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{80,96}$")

DEFAULT_CACHE_PATH = Path.home() / ".quant_b2b_intel" / "payment_passes.json"
_MEMORY_PASS_CACHE: dict[str, dict[str, Any]] = {}


def _utc_iso(ts: int | float) -> str:
    return dt.datetime.fromtimestamp(int(ts), tz=dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _get_cache_path() -> Path:
    override = (os.environ.get("QUANT_INTEL_PASS_CACHE") or "").strip()
    return Path(override) if override else DEFAULT_CACHE_PATH


def _rpc_post(url: str, payload: dict[str, Any], timeout: float = 12.0) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "quant-b2b-intel-mcp/1.3.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        if not isinstance(data, dict):
            raise RuntimeError(f"Invalid JSON-RPC response from {url}")
        return data


def _rpc_failover(urls: tuple[str, ...], method: str, params: list[Any], timeout: float = 12.0) -> Any:
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    last_err: Exception | None = None
    for url in urls:
        try:
            resp = _rpc_post(url, payload, timeout=timeout)
            if "error" in resp and resp["error"]:
                err_obj = resp["error"]
                msg = err_obj.get("message") if isinstance(err_obj, dict) else str(err_obj)
                raise RuntimeError(f"RPC {method} error from {url}: {msg}")
            return resp.get("result")
        except Exception as exc:
            last_err = exc
            continue
    raise RuntimeError(f"All RPC endpoints failed for {method}: {last_err}")


def classify_tier_from_raw(amount_raw: int) -> tuple[str, int, str] | None:
    for min_raw, slug, ttl_secs, label in PASS_TIERS:
        if amount_raw >= min_raw:
            return slug, ttl_secs, label
    return None


def detect_payment_chain(tx_ref: str) -> str | None:
    """Detect chain from `tx_ref` (supports optional `base:` / `solana:` prefix)."""
    cleaned = tx_ref.strip()
    if ":" in cleaned:
        prefix, rest = cleaned.split(":", 1)
        p_low = prefix.strip().lower()
        rest = rest.strip()
        if p_low in ("base", "evm", "eth", "8453") and EVM_TX_RE.match(rest):
            return "base"
        if p_low in ("sol", "solana") and SOL_SIG_RE.match(rest):
            return "solana"
    if EVM_TX_RE.match(cleaned):
        return "base"
    if SOL_SIG_RE.match(cleaned):
        return "solana"
    return None


def normalize_tx_id(tx_ref: str) -> str:
    cleaned = tx_ref.strip()
    if ":" in cleaned:
        prefix, rest = cleaned.split(":", 1)
        if prefix.strip().lower() in ("base", "evm", "eth", "8453", "sol", "solana"):
            cleaned = rest.strip()
    if EVM_TX_RE.match(cleaned):
        return "0x" + cleaned[2:].lower()
    return cleaned


def parse_base_receipt_usdc(
    receipt: dict[str, Any],
    block: dict[str, Any] | None,
    latest_block_hex: str | None = None,
) -> dict[str, Any]:
    """Pure deterministic validator for a Base Mainnet transaction receipt & block."""
    if not isinstance(receipt, dict) or not receipt.get("blockNumber"):
        return {"ok": False, "reason": "Transaction receipt not found or still pending on Base Mainnet."}

    status_hex = str(receipt.get("status") or "").lower()
    if status_hex != "0x1":
        return {"ok": False, "reason": f"Base transaction reverted or failed (status={status_hex})."}

    tx_block = int(str(receipt["blockNumber"]), 16)
    confirmations = 1
    if latest_block_hex:
        try:
            confirmations = max(0, int(str(latest_block_hex), 16) - tx_block + 1)
        except ValueError:
            confirmations = 1
    if confirmations < 1:
        return {"ok": False, "reason": "Base transaction has 0 confirmations."}

    total_raw_to_treasury = 0
    payers: list[str] = []
    for log in receipt.get("logs") or []:
        if not isinstance(log, dict) or log.get("removed") is True:
            continue
        if str(log.get("address") or "").lower() != BASE_USDC_LOWER:
            continue
        topics = log.get("topics") or []
        if not isinstance(topics, list) or len(topics) < 3:
            continue
        if str(topics[0]).lower() != ERC20_TRANSFER_TOPIC0:
            continue
        if str(topics[2]).lower() != BASE_TREASURY_TOPIC:
            continue
        raw_data = str(log.get("data") or "0x0")
        try:
            amt = int(raw_data, 16)
        except ValueError:
            continue
        if amt > 0:
            total_raw_to_treasury += amt
            t1 = str(topics[1]).lower()
            if len(t1) == 66:
                sender = "0x" + t1[-40:]
                if sender not in payers:
                    payers.append(sender)

    if total_raw_to_treasury <= 0:
        return {
            "ok": False,
            "reason": (
                f"No official Base USDC ({BASE_USDC_CONTRACT}) Transfer event to treasury "
                f"{BASE_TREASURY} found in transaction."
            ),
        }

    if total_raw_to_treasury < MIN_RAW_USDC:
        sent_usdc = total_raw_to_treasury / USDC_UNIT
        return {
            "ok": False,
            "reason": (
                f"USDC transfer amount ({sent_usdc:.6f} USDC) is below the 0.25 USDC minimum pass tier "
                "(dust / address-poisoning transfers are rejected)."
            ),
        }

    if isinstance(block, dict) and block.get("timestamp"):
        tx_ts = int(str(block["timestamp"]), 16)
    else:
        tx_ts = int(time.time())

    return {
        "ok": True,
        "chain": "base",
        "chain_id": BASE_CHAIN_ID,
        "token_contract": BASE_USDC_CONTRACT,
        "treasury_recipient": BASE_TREASURY,
        "payer": payers[0] if payers else str(receipt.get("from") or ""),
        "amount_raw": total_raw_to_treasury,
        "amount_usdc": round(total_raw_to_treasury / USDC_UNIT, 6),
        "block_number": tx_block,
        "confirmations": confirmations,
        "tx_timestamp": tx_ts,
    }


def parse_solana_tx_usdc(tx_data: dict[str, Any]) -> dict[str, Any]:
    """Pure deterministic validator for a Solana Mainnet `getTransaction` result."""
    if not isinstance(tx_data, dict):
        return {"ok": False, "reason": "Transaction signature not found or not yet confirmed on Solana Mainnet."}

    meta = tx_data.get("meta")
    if not isinstance(meta, dict):
        return {"ok": False, "reason": "Solana transaction metadata missing."}

    if meta.get("err") is not None:
        return {"ok": False, "reason": f"Solana transaction failed on-chain (err={meta.get('err')})."}

    pre_by_idx: dict[int, int] = {}
    post_by_idx: dict[int, int] = {}

    for entry in meta.get("preTokenBalances") or []:
        if not isinstance(entry, dict):
            continue
        if entry.get("mint") == SOLANA_USDC_MINT and entry.get("owner") == SOLANA_TREASURY:
            idx = int(entry.get("accountIndex", -1))
            amt_str = str((entry.get("uiTokenAmount") or {}).get("amount") or "0")
            if idx >= 0 and amt_str.isdigit():
                pre_by_idx[idx] = int(amt_str)

    for entry in meta.get("postTokenBalances") or []:
        if not isinstance(entry, dict):
            continue
        if entry.get("mint") == SOLANA_USDC_MINT and entry.get("owner") == SOLANA_TREASURY:
            idx = int(entry.get("accountIndex", -1))
            amt_str = str((entry.get("uiTokenAmount") or {}).get("amount") or "0")
            if idx >= 0 and amt_str.isdigit():
                post_by_idx[idx] = int(amt_str)

    all_indices = set(pre_by_idx) | set(post_by_idx)
    net_raw_delta = sum(post_by_idx.get(i, 0) - pre_by_idx.get(i, 0) for i in all_indices)

    if net_raw_delta <= 0:
        return {
            "ok": False,
            "reason": (
                f"No positive official Solana USDC ({SOLANA_USDC_MINT}) balance credit to treasury "
                f"{SOLANA_TREASURY} found in transaction."
            ),
        }

    if net_raw_delta < MIN_RAW_USDC:
        sent_usdc = net_raw_delta / USDC_UNIT
        return {
            "ok": False,
            "reason": (
                f"Solana USDC credit ({sent_usdc:.6f} USDC) is below the 0.25 USDC minimum pass tier "
                "(dust transfers are rejected)."
            ),
        }

    block_time = tx_data.get("blockTime")
    tx_ts = int(block_time) if isinstance(block_time, (int, float)) and block_time > 0 else int(time.time())

    payer = ""
    tx_inner = tx_data.get("transaction") or {}
    msg = tx_inner.get("message") if isinstance(tx_inner, dict) else {}
    acct_keys = msg.get("accountKeys") if isinstance(msg, dict) else []
    if isinstance(acct_keys, list) and acct_keys:
        first_key = acct_keys[0]
        payer = first_key.get("pubkey", "") if isinstance(first_key, dict) else str(first_key)

    return {
        "ok": True,
        "chain": "solana",
        "token_mint": SOLANA_USDC_MINT,
        "treasury_recipient": SOLANA_TREASURY,
        "payer": payer,
        "amount_raw": net_raw_delta,
        "amount_usdc": round(net_raw_delta / USDC_UNIT, 6),
        "slot": tx_data.get("slot"),
        "tx_timestamp": tx_ts,
    }


def _finalize_pass_record(tx_id: str, parsed: dict[str, Any], now_ts: int | None = None) -> dict[str, Any]:
    now = int(now_ts if now_ts is not None else time.time())
    if not parsed.get("ok"):
        return {"verified": False, "tx_id": tx_id, "error": parsed.get("reason", "Verification failed.")}

    tier_info = classify_tier_from_raw(int(parsed["amount_raw"]))
    if tier_info is None:
        return {"verified": False, "tx_id": tx_id, "error": "Transfer below minimum 0.25 USDC tier."}

    tier_slug, ttl_secs, tier_label = tier_info
    tx_ts = int(parsed["tx_timestamp"])
    if tx_ts > now + 600:
        return {"verified": False, "tx_id": tx_id, "error": "Invalid block timestamp in future."}

    expires_ts = tx_ts + ttl_secs
    remaining_secs = expires_ts - now
    if remaining_secs <= 0:
        return {
            "verified": False,
            "expired": True,
            "tx_id": tx_id,
            "chain": parsed["chain"],
            "amount_usdc": parsed["amount_usdc"],
            "pass_tier": tier_slug,
            "tx_timestamp_utc": _utc_iso(tx_ts),
            "expired_at_utc": _utc_iso(expires_ts),
            "error": (
                f"Pass `{tier_label}` for tx `{tx_id}` expired at {_utc_iso(expires_ts)}. "
                "Send a new Base or Solana USDC transfer (>= 0.25 USDC) to unlock a fresh pass."
            ),
        }

    explorer = (
        f"https://basescan.org/tx/{tx_id}"
        if parsed["chain"] == "base"
        else f"https://solscan.io/tx/{tx_id}"
    )
    record = {
        "verified": True,
        "tx_id": tx_id,
        "chain": parsed["chain"],
        "payer": parsed.get("payer", ""),
        "treasury_recipient": parsed["treasury_recipient"],
        "amount_usdc": parsed["amount_usdc"],
        "amount_raw": parsed["amount_raw"],
        "pass_tier": tier_slug,
        "pass_label": tier_label,
        "tx_timestamp": tx_ts,
        "tx_timestamp_utc": _utc_iso(tx_ts),
        "expires_ts": expires_ts,
        "expires_at_utc": _utc_iso(expires_ts),
        "remaining_hours": round(remaining_secs / 3600.0, 2),
        "explorer_url": explorer,
    }
    return record


def _load_disk_passes() -> dict[str, dict[str, Any]]:
    path = _get_cache_path()
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        passes = raw.get("passes") if isinstance(raw, dict) else None
        return passes if isinstance(passes, dict) else {}
    except Exception:
        return {}


def _save_disk_pass(record: dict[str, Any]) -> None:
    if not record.get("verified"):
        return
    tx_id = str(record["tx_id"])
    _MEMORY_PASS_CACHE[tx_id] = record
    path = _get_cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        passes = _load_disk_passes()
        now = int(time.time())
        active_passes = {
            k: v for k, v in passes.items() if isinstance(v, dict) and int(v.get("expires_ts", 0)) > now
        }
        active_passes[tx_id] = record
        payload = {
            "updated_at_utc": _utc_iso(now),
            "active_tx_id": tx_id,
            "passes": active_passes,
        }
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except Exception:
        pass


def get_cached_active_pass(tx_ref: str = "") -> dict[str, Any] | None:
    """Return an already-verified unexpired pass from memory or disk without an RPC round-trip."""
    now = int(time.time())
    if tx_ref.strip():
        tx_id = normalize_tx_id(tx_ref)
        cached = _MEMORY_PASS_CACHE.get(tx_id) or _load_disk_passes().get(tx_id)
        if isinstance(cached, dict) and cached.get("verified") and int(cached.get("expires_ts", 0)) > now:
            rec = dict(cached)
            rec["remaining_hours"] = round((int(rec["expires_ts"]) - now) / 3600.0, 2)
            return rec
        return None

    # Check any active cached pass on disk or in memory (most recent expiry wins)
    candidates: list[dict[str, Any]] = []
    for src in (_MEMORY_PASS_CACHE, _load_disk_passes()):
        for rec in src.values():
            if isinstance(rec, dict) and rec.get("verified") and int(rec.get("expires_ts", 0)) > now:
                candidates.append(rec)
    if not candidates:
        return None
    best = max(candidates, key=lambda r: int(r.get("expires_ts", 0)))
    out = dict(best)
    out["remaining_hours"] = round((int(out["expires_ts"]) - now) / 3600.0, 2)
    return out


def verify_onchain_usdc_payment(tx_ref: str) -> dict[str, Any]:
    """Verify a Base (`0x...`) or Solana (`5...`) USDC transfer on-chain and cache the unlocked pass."""
    if not tx_ref or not str(tx_ref).strip():
        return {
            "verified": False,
            "error": "Empty `payment_tx`. Pass a Base Mainnet tx hash (`0x...`) or Solana tx signature.",
        }

    cached = get_cached_active_pass(tx_ref)
    if cached is not None:
        return {**cached, "cache_hit": True}

    chain = detect_payment_chain(tx_ref)
    tx_id = normalize_tx_id(tx_ref)
    if chain is None:
        return {
            "verified": False,
            "tx_id": tx_id,
            "error": (
                "Unrecognized transaction format. Provide either a 66-char Base Mainnet tx hash (`0x...`) "
                "or a Base58 Solana Mainnet transaction signature."
            ),
        }

    try:
        if chain == "base":
            receipt = _rpc_failover(BASE_RPC_URLS, "eth_getTransactionReceipt", [tx_id])
            if not receipt:
                return {
                    "verified": False,
                    "tx_id": tx_id,
                    "chain": "base",
                    "error": "Transaction not found on Base Mainnet (check hash or wait 2s for block inclusion).",
                }
            block = _rpc_failover(BASE_RPC_URLS, "eth_getBlockByNumber", [receipt["blockNumber"], False])
            latest_hex = _rpc_failover(BASE_RPC_URLS, "eth_blockNumber", [])
            parsed = parse_base_receipt_usdc(receipt, block, latest_hex)
        else:
            tx_data = _rpc_failover(
                SOLANA_RPC_URLS,
                "getTransaction",
                [tx_id, {"encoding": "jsonParsed", "commitment": "confirmed", "maxSupportedTransactionVersion": 0}],
            )
            if not tx_data:
                return {
                    "verified": False,
                    "tx_id": tx_id,
                    "chain": "solana",
                    "error": "Transaction signature not found on Solana Mainnet (wait ~2s for confirmation).",
                }
            parsed = parse_solana_tx_usdc(tx_data)
    except Exception as exc:
        return {
            "verified": False,
            "tx_id": tx_id,
            "chain": chain,
            "error": f"On-chain RPC verification error: {exc}",
        }

    record = _finalize_pass_record(tx_id, parsed)
    if record.get("verified"):
        _save_disk_pass(record)
    return record


def resolve_active_usdc_pass(explicit_payment_tx: str = "") -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Return `(active_pass, verification_error_if_explicit_tx_failed)`.

    Resolution priority:
    1. `explicit_payment_tx` argument passed to the MCP tool call.
    2. `USDC_PAYMENT_TX` or `QUANT_INTEL_PAYMENT_TX` environment variable.
    3. Any unexpired pass cached in `~/.quant_b2b_intel/payment_passes.json`.
    """
    tx_candidate = (
        explicit_payment_tx.strip()
        or (os.environ.get("USDC_PAYMENT_TX") or "").strip()
        or (os.environ.get("QUANT_INTEL_PAYMENT_TX") or "").strip()
    )
    if tx_candidate:
        res = verify_onchain_usdc_payment(tx_candidate)
        if res.get("verified"):
            return res, None
        return None, res

    cached = get_cached_active_pass()
    if cached is not None:
        return cached, None
    return None, None


def build_usdc_payment_instructions() -> dict[str, Any]:
    """Machine-readable x402 / Agent-Wallet / human developer direct USDC unlock specification."""
    active = get_cached_active_pass()
    return {
        "protocol": "x402-direct-onchain-usdc-v1",
        "signup_required": False,
        "platform_fee_pct": 0.0,
        "active_pass": active,
        "accepted_networks": [
            {
                "network": "Base Mainnet",
                "chain_id": BASE_CHAIN_ID,
                "token_symbol": "USDC",
                "token_contract": BASE_USDC_CONTRACT,
                "decimals": USDC_DECIMALS,
                "recipient_address": BASE_TREASURY,
                "tx_format": "0x + 64 hex chars",
            },
            {
                "network": "Solana Mainnet",
                "token_symbol": "USDC",
                "token_mint": SOLANA_USDC_MINT,
                "decimals": USDC_DECIMALS,
                "recipient_owner_address": SOLANA_TREASURY,
                "tx_format": "Base58 transaction signature",
            },
        ],
        "pass_tiers": [
            {
                "tier": "48h_sprint_pass",
                "min_amount_usdc": 0.25,
                "duration_hours": 48,
                "scope": "Unlimited live queries across all 4 engines (Polymarket/Kalshi L2, Perp Carry, Shopify Leads, SEC EDGAR Form 4 & XBRL) for 48 hours",
            },
            {
                "tier": "30d_pro_agent_pass",
                "min_amount_usdc": 2.00,
                "duration_hours": 720,
                "scope": "Unlimited live queries across all 4 engines for 30 days",
            },
            {
                "tier": "365d_institutional_desk_pass",
                "min_amount_usdc": 9.00,
                "duration_hours": 8760,
                "scope": "Unlimited live queries across all 4 engines for 365 days",
            },
        ],
        "how_to_unlock_in_one_step": [
            "1. Transfer >= 0.25 USDC on Base Mainnet (to 0xfd2501C23988d964cEc7d6F73de5260Ade7f5513) OR Solana Mainnet (to 9tQL4dqZumquzXaESRVHtP6XV2XCmJn1s7rviEtLQ3b1).",
            "2. Pass `payment_tx=\"<tx_hash_or_signature>\"` directly to ANY MCP tool call (or call `verify_usdc_payment_pass(payment_tx=...)` once, or set `USDC_PAYMENT_TX` in MCP `env`).",
            "3. Receipt is verified directly against Base / Solana Mainnet RPCs in <1.5s and cached locally until expiry.",
        ],
    }
