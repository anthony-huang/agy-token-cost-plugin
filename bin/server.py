#!/usr/bin/env python3
"""Antigravity Token Cost MCP App server."""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

APP_URI = "ui://token-cost/app.html"

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_HTML_PATH = PLUGIN_ROOT / "ui" / "app.html"

MODELS_DEV_URL = "https://models.dev/api.json"
REMOTE_CACHE_TTL_SECONDS = 24 * 60 * 60
SYNC_PROVIDERS = ("google", "anthropic", "openai")
REASONING_SUFFIXES = ("-high", "-medium", "-low", "-minimal", "-thinking")

BRAIN_ROOTS: tuple[tuple[str, Path], ...] = (
    ("Antigravity", Path.home() / ".gemini" / "antigravity" / "brain"),
    ("CLI", Path.home() / ".gemini" / "antigravity-cli" / "brain"),
    ("IDE", Path.home() / ".gemini" / "antigravity-ide" / "brain"),
)

SUMMARIES_DB = Path.home() / ".gemini" / "antigravity" / "conversation_summaries.db"

# Built-in fallback rates in USD per 1M tokens.
DEFAULT_PRICING: dict[str, dict[str, Any]] = {
    "gemini-4-hydrogen": {"input": 1.50, "cache_read": 0.075, "output": 7.50, "display_name": "Gemini 4 Hydrogen"},
    "gemini-4-neon": {"input": 3.00, "cache_read": 0.15, "output": 15.00, "display_name": "Gemini 4 Neon"},
    "gemini-4-argon": {"input": 4.00, "cache_read": 0.20, "output": 20.00, "display_name": "Gemini 4 Argon"},
    "gemini-4-carbon": {"input": 4.00, "cache_read": 0.20, "output": 20.00, "display_name": "Gemini 4 Carbon"},
    "gemini-3.8-flash": {"input": 0.75, "cache_read": 0.075, "output": 3.75, "display_name": "Gemini 3.8 Flash"},
    "gemini-3.5-flash-lite": {"input": 0.30, "cache_read": 0.03, "output": 2.50, "display_name": "Gemini 3.5 Flash Lite"},
    "flash": {"input": 0.30, "cache_read": 0.03, "output": 2.50},
    "pro": {"input": 1.25, "cache_read": 0.125, "output": 10.00},
    "sonnet": {"input": 3.00, "cache_read": 0.30, "output": 15.00},
    "opus": {"input": 5.00, "cache_read": 0.50, "output": 25.00},
    "default": {"input": 1.50, "cache_read": 0.075, "output": 7.50},
}

DATA_DIR = Path.home() / ".gemini" / "antigravity" / "plugin_data" / "token-cost"


def _pricing_file() -> Path:
    return DATA_DIR / "pricing.json"


def _remote_pricing_file() -> Path:
    return DATA_DIR / "remote_pricing.json"


def _clean_rate_entry(v: dict[str, Any]) -> dict[str, Any]:
    in_rate = max(0.0, float(v.get("input", 0.0) or 0.0))
    # Default cache_read to 10% of input if omitted by a provider record that supports caching, else 0.0.
    raw_cache = v.get("cache_read")
    cache_rate = max(0.0, float(raw_cache)) if raw_cache is not None else round(in_rate * 0.1, 6)
    out_rate = max(0.0, float(v.get("output", 0.0) or 0.0))
    entry: dict[str, Any] = {
        "input": in_rate,
        "cache_read": cache_rate,
        "output": out_rate,
    }
    if v.get("display_name"):
        entry["display_name"] = str(v["display_name"])
    if isinstance(v.get("tiers"), list) and v["tiers"]:
        entry["tiers"] = v["tiers"]
    return entry


def load_custom_pricing() -> dict[str, dict[str, Any]]:
    path = _pricing_file()
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {
                str(k).strip().lower(): _clean_rate_entry(v)
                for k, v in raw.items()
                if str(k).strip() and isinstance(v, dict)
            }
    except Exception:
        pass
    return {}


def save_custom_pricing(new_pricing: dict[str, Any]) -> dict[str, dict[str, Any]]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    cleaned: dict[str, dict[str, Any]] = {}
    for k, v in new_pricing.items():
        if not isinstance(v, dict):
            continue
        key = str(k).strip().lower()
        if not key:
            continue
        cleaned[key] = {
            "input": max(0.0, float(v.get("input", 0.0))),
            "cache_read": max(0.0, float(v.get("cache_read", 0.0))),
            "output": max(0.0, float(v.get("output", 0.0))),
        }
    _pricing_file().write_text(json.dumps(cleaned, indent=2), encoding="utf-8")
    return load_custom_pricing()


def fetch_remote_pricing(force: bool = False) -> dict[str, Any]:
    """Load cached remote catalog or fetch fresh rates from models.dev."""
    cache_path = _remote_pricing_file()
    cached: dict[str, Any] | None = None
    if cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            cached = None

    if cached and not force:
        fetched_ts = float(cached.get("fetched_epoch") or 0.0)
        if time.time() - fetched_ts < REMOTE_CACHE_TTL_SECONDS and isinstance(cached.get("models"), dict):
            return cached

    try:
        req = urllib.request.Request(
            MODELS_DEV_URL,
            headers={"User-Agent": "antigravity-token-cost/0.2"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        models: dict[str, dict[str, Any]] = {}
        for provider in SYNC_PROVIDERS:
            prov_models = raw.get(provider, {}).get("models", {})
            if not isinstance(prov_models, dict):
                continue
            for model_id, info in prov_models.items():
                if not isinstance(info, dict):
                    continue
                cost = info.get("cost")
                if not isinstance(cost, dict):
                    continue
                if "input" not in cost and "output" not in cost:
                    continue
                key = str(model_id).strip().lower()
                tiers = []
                for t in cost.get("tiers") or []:
                    tier_meta = t.get("tier") or {}
                    if tier_meta.get("type") == "context" and tier_meta.get("size"):
                        tiers.append(
                            {
                                "size": int(tier_meta["size"]),
                                "input": float(t.get("input", cost.get("input", 0.0))),
                                "cache_read": float(
                                    t.get("cache_read", cost.get("cache_read", 0.0))
                                ),
                                "output": float(t.get("output", cost.get("output", 0.0))),
                            }
                        )
                models[key] = _clean_rate_entry(
                    {
                        "input": cost.get("input", 0.0),
                        "cache_read": cost.get("cache_read"),
                        "output": cost.get("output", 0.0),
                        "display_name": info.get("name"),
                        "tiers": tiers,
                    }
                )
        payload = {
            "source": MODELS_DEV_URL,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "fetched_epoch": time.time(),
            "count": len(models),
            "models": models,
        }
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return payload
    except Exception as exc:
        if cached and isinstance(cached.get("models"), dict):
            cached = dict(cached)
            cached["sync_error"] = str(exc)
            return cached
        return {
            "source": MODELS_DEV_URL,
            "fetched_at": None,
            "fetched_epoch": 0,
            "count": 0,
            "models": {},
            "sync_error": str(exc),
        }


def build_pricing_catalog(
    custom: dict[str, dict[str, Any]],
    synced: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Merge pricing layers: custom overrides > synced catalog > built-in defaults."""
    merged: dict[str, dict[str, Any]] = {}
    for k, v in DEFAULT_PRICING.items():
        merged[k] = {**v, "source": "builtin"}
    for k, v in synced.items():
        merged[k] = {**v, "source": "synced"}
    for k, v in custom.items():
        existing_name = merged.get(k, {}).get("display_name")
        entry = {**v, "source": "custom"}
        if existing_name and "display_name" not in entry:
            entry["display_name"] = existing_name
        merged[k] = entry
    return merged


def strip_reasoning_suffix(model_id: str) -> tuple[str, str | None]:
    low = (model_id or "").strip().lower()
    effort: str | None = None
    for suffix in REASONING_SUFFIXES:
        if low.endswith(suffix):
            low = low[: -len(suffix)]
            effort = suffix[1:].capitalize()
            break
    if low.endswith("-tiered"):
        low = low[: -len("-tiered")]
    return low, effort


def format_model_name(model_id: str, catalog: dict[str, dict[str, Any]] | None = None) -> str:
    if not model_id:
        return "Unknown"
    low = model_id.strip().lower()
    base, effort = strip_reasoning_suffix(low)
    if catalog:
        if low in catalog and catalog[low].get("display_name"):
            return str(catalog[low]["display_name"])
        if base in catalog and catalog[base].get("display_name"):
            name = str(catalog[base]["display_name"])
            return f"{name} ({effort})" if effort else name
    parts = base.replace("_", "-").split("-")
    pretty = " ".join(p.capitalize() if not p.isdigit() else p for p in parts)
    return f"{pretty} ({effort})" if effort else pretty


def resolve_rates(
    model_id: str,
    catalog: dict[str, dict[str, Any]],
    context_tokens: int = 0,
) -> tuple[str, dict[str, Any], str, str]:
    """Return (rate_key, effective_rates, match_type, rate_source)."""
    low = (model_id or "").strip().lower()
    base, _ = strip_reasoning_suffix(low)

    chosen_key: str | None = None
    match_type = "default"

    if low == "unknown" or not low:
        chosen_key = "default"
        match_type = "unrecorded"
    elif low in catalog:
        chosen_key = low
        match_type = "exact"
    elif base != low and base in catalog:
        chosen_key = base
        match_type = "normalized"
    else:
        candidates = [k for k in catalog if k != "default" and k in low]
        if candidates:
            chosen_key = max(candidates, key=len)
            match_type = "substring"
        else:
            chosen_key = "default"
            match_type = "default"

    entry = catalog.get(chosen_key) or catalog.get("default") or DEFAULT_PRICING["default"]
    rates = {
        "input": float(entry["input"]),
        "cache_read": float(entry["cache_read"]),
        "output": float(entry["output"]),
    }

    # Apply context-size tier if the catalog defines one (e.g., >200k tokens).
    tiers = entry.get("tiers") or []
    if tiers and context_tokens > 0:
        applicable = [t for t in tiers if context_tokens > int(t.get("size", 0))]
        if applicable:
            top_tier = max(applicable, key=lambda t: int(t.get("size", 0)))
            rates = {
                "input": float(top_tier["input"]),
                "cache_read": float(top_tier["cache_read"]),
                "output": float(top_tier["output"]),
            }

    return chosen_key, rates, match_type, str(entry.get("source", "builtin"))


def compute_step_cost(
    input_tokens: int,
    cache_read_tokens: int,
    output_tokens: int,
    rates: dict[str, float],
) -> dict[str, float]:
    c_in = (input_tokens / 1_000_000.0) * rates["input"]
    c_cache = (cache_read_tokens / 1_000_000.0) * rates["cache_read"]
    c_out = (output_tokens / 1_000_000.0) * rates["output"]
    return {
        "input_cost_usd": c_in,
        "cache_cost_usd": c_cache,
        "output_cost_usd": c_out,
        "total_cost_usd": c_in + c_cache + c_out,
    }


def load_summary_metadata() -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    if not SUMMARIES_DB.exists():
        return result
    try:
        conn = sqlite3.connect(f"file:{SUMMARIES_DB}?mode=ro", uri=True, timeout=1.0)
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT conversation_id, title, preview, last_modified_time, parent_conversation_id "
            "FROM conversation_summaries"
        ).fetchall()
        for row in rows:
            result[row["conversation_id"]] = {
                "title": (row["title"] or "").strip(),
                "preview": (row["preview"] or "").strip(),
                "last_modified_time": row["last_modified_time"],
                "parent_conversation_id": (row["parent_conversation_id"] or "").strip(),
            }
        conn.close()
    except Exception:
        pass
    return result


_USER_REQ_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL)


def extract_first_prompt(content: str) -> str:
    if not content:
        return ""
    m = _USER_REQ_RE.search(content)
    text = m.group(1) if m else content
    first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
    return first_line[:90] + ("..." if len(first_line) > 90 else "")


def parse_transcript(
    path: Path,
    source_label: str,
    conv_id: str,
    meta: dict[str, Any] | None,
    catalog: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    try:
        stat = path.stat()
    except OSError:
        return None

    steps: list[dict[str, Any]] = []
    first_prompt = ""
    models_seen: dict[str, dict[str, Any]] = {}

    tot_in = 0
    tot_cache = 0
    tot_out = 0
    tot_cost = 0.0
    tot_in_cost = 0.0
    tot_cache_cost = 0.0
    tot_out_cost = 0.0
    last_ts = ""
    has_fallback_rate = False
    has_unrecorded_model = False

    try:
        with path.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue

                if not first_prompt and entry.get("type") == "USER_INPUT":
                    first_prompt = extract_first_prompt(str(entry.get("content", "")))

                if "input_tokens" not in entry and "output_tokens" not in entry and "cache_read_tokens" not in entry:
                    continue

                in_tok = int(entry.get("input_tokens") or 0)
                cache_tok = int(entry.get("cache_read_tokens") or 0)
                out_tok = int(entry.get("output_tokens") or 0)
                context_tok = in_tok + cache_tok
                model_id = str(entry.get("model") or "unknown")
                rate_key, rates, match_type, rate_source = resolve_rates(
                    model_id, catalog, context_tokens=context_tok
                )
                if match_type in ("substring", "default"):
                    has_fallback_rate = True
                elif match_type == "unrecorded":
                    has_unrecorded_model = True

                costs = compute_step_cost(in_tok, cache_tok, out_tok, rates)
                model_label = format_model_name(model_id, catalog)

                tot_in += in_tok
                tot_cache += cache_tok
                tot_out += out_tok
                tot_cost += costs["total_cost_usd"]
                tot_in_cost += costs["input_cost_usd"]
                tot_cache_cost += costs["cache_cost_usd"]
                tot_out_cost += costs["output_cost_usd"]

                ts = str(entry.get("created_at") or "")
                if ts:
                    last_ts = ts

                steps.append(
                    {
                        "step_index": int(entry.get("step_index") or 0),
                        "created_at": ts,
                        "model": model_id,
                        "model_label": model_label,
                        "rate_key": rate_key,
                        "match_type": match_type,
                        "rate_source": rate_source,
                        "input_tokens": in_tok,
                        "cache_read_tokens": cache_tok,
                        "output_tokens": out_tok,
                        "context_tokens": context_tok,
                        "cost_usd": round(costs["total_cost_usd"], 6),
                        "cumulative_cost_usd": round(tot_cost, 6),
                    }
                )

                m_agg = models_seen.setdefault(
                    model_id,
                    {
                        "model": model_id,
                        "model_label": model_label,
                        "rate_key": rate_key,
                        "match_type": match_type,
                        "rate_source": rate_source,
                        "rates": rates,
                        "steps": 0,
                        "input_tokens": 0,
                        "cache_read_tokens": 0,
                        "output_tokens": 0,
                        "cost_usd": 0.0,
                    },
                )
                m_agg["steps"] += 1
                m_agg["input_tokens"] += in_tok
                m_agg["cache_read_tokens"] += cache_tok
                m_agg["output_tokens"] += out_tok
                m_agg["cost_usd"] += costs["total_cost_usd"]
    except OSError:
        return None

    if not steps:
        return None

    title = (meta or {}).get("title") or first_prompt or f"Session {conv_id[:8]}"
    mtime_iso = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat()

    for m_agg in models_seen.values():
        m_agg["cost_usd"] = round(m_agg["cost_usd"], 6)

    return {
        "conversation_id": conv_id,
        "title": title,
        "source": source_label,
        "parent_conversation_id": (meta or {}).get("parent_conversation_id", ""),
        "last_updated": last_ts or mtime_iso,
        "mtime": stat.st_mtime,
        "step_count": len(steps),
        "input_tokens": tot_in,
        "cache_read_tokens": tot_cache,
        "output_tokens": tot_out,
        "total_tokens": tot_in + tot_cache + tot_out,
        "input_cost_usd": round(tot_in_cost, 6),
        "cache_cost_usd": round(tot_cache_cost, 6),
        "output_cost_usd": round(tot_out_cost, 6),
        "total_cost_usd": round(tot_cost, 6),
        "has_fallback_rate": has_fallback_rate,
        "has_unrecorded_model": has_unrecorded_model,
        "models": list(models_seen.values()),
        "steps": steps,
        "transcript_path": str(path),
    }


def collect_usage(
    conversation_id: str | None = None,
    limit: int = 40,
    force_sync: bool = False,
) -> dict[str, Any]:
    custom_pricing = load_custom_pricing()
    remote_info = fetch_remote_pricing(force=force_sync)
    synced_models = remote_info.get("models") if isinstance(remote_info.get("models"), dict) else {}
    catalog = build_pricing_catalog(custom_pricing, synced_models)

    meta_map = load_summary_metadata()
    parsed: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for source_label, root in BRAIN_ROOTS:
        if not root.is_dir():
            continue
        for transcript_path in root.glob("*/.system_generated/logs/transcript.jsonl"):
            conv_id = transcript_path.parent.parent.parent.name
            if conv_id in seen_ids:
                continue
            item = parse_transcript(
                transcript_path,
                source_label,
                conv_id,
                meta_map.get(conv_id),
                catalog,
            )
            if item is not None:
                seen_ids.add(conv_id)
                parsed.append(item)

    parsed.sort(key=lambda c: c["mtime"], reverse=True)

    active_env_id = os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "").strip()
    target_id = (conversation_id or "").strip() or active_env_id
    selected = next((c for c in parsed if c["conversation_id"] == target_id), None)
    if selected is None and parsed:
        selected = parsed[0]

    global_totals = {
        "conversations": len(parsed),
        "steps": sum(c["step_count"] for c in parsed),
        "input_tokens": sum(c["input_tokens"] for c in parsed),
        "cache_read_tokens": sum(c["cache_read_tokens"] for c in parsed),
        "output_tokens": sum(c["output_tokens"] for c in parsed),
        "total_tokens": sum(c["total_tokens"] for c in parsed),
        "total_cost_usd": round(sum(c["total_cost_usd"] for c in parsed), 6),
    }

    global_models: dict[str, dict[str, Any]] = {}
    unmatched_models: dict[str, dict[str, Any]] = {}
    for conv in parsed:
        for m in conv["models"]:
            entry = global_models.setdefault(
                m["model"],
                {
                    "model": m["model"],
                    "model_label": m["model_label"],
                    "rate_key": m["rate_key"],
                    "match_type": m["match_type"],
                    "rate_source": m["rate_source"],
                    "rates": m["rates"],
                    "steps": 0,
                    "input_tokens": 0,
                    "cache_read_tokens": 0,
                    "output_tokens": 0,
                    "cost_usd": 0.0,
                },
            )
            entry["steps"] += m["steps"]
            entry["input_tokens"] += m["input_tokens"]
            entry["cache_read_tokens"] += m["cache_read_tokens"]
            entry["output_tokens"] += m["output_tokens"]
            entry["cost_usd"] += m["cost_usd"]

            if m["match_type"] in ("substring", "default"):
                unmatched_models[m["model"]] = {
                    "model": m["model"],
                    "model_label": m["model_label"],
                    "matched_rule": m["rate_key"],
                    "match_type": m["match_type"],
                    "rates": m["rates"],
                }

    for entry in global_models.values():
        entry["cost_usd"] = round(entry["cost_usd"], 6)

    conv_summaries = [
        {
            "conversation_id": c["conversation_id"],
            "title": c["title"],
            "source": c["source"],
            "is_subagent": bool(c["parent_conversation_id"]),
            "last_updated": c["last_updated"],
            "step_count": c["step_count"],
            "input_tokens": c["input_tokens"],
            "cache_read_tokens": c["cache_read_tokens"],
            "output_tokens": c["output_tokens"],
            "total_tokens": c["total_tokens"],
            "total_cost_usd": c["total_cost_usd"],
            "has_fallback_rate": c["has_fallback_rate"],
            "has_unrecorded_model": c["has_unrecorded_model"],
            "models": [m["model_label"] for m in c["models"]],
        }
        for c in parsed[: max(1, min(limit, 100))]
    ]

    # Build a compact, editable pricing rules view: custom rules + seen models + built-ins,
    # keeping full synced catalog compactly available for the toggle view.
    seen_rate_keys = {m["rate_key"] for m in global_models.values()}
    active_keys = set(custom_pricing.keys()) | set(DEFAULT_PRICING.keys()) | seen_rate_keys
    active_pricing = {k: catalog[k] for k in sorted(active_keys) if k in catalog}

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "selected_conversation_id": selected["conversation_id"] if selected else None,
        "selected": selected,
        "conversations": conv_summaries,
        "global_totals": global_totals,
        "global_models": sorted(global_models.values(), key=lambda x: x["cost_usd"], reverse=True),
        "unmatched_models": sorted(unmatched_models.values(), key=lambda x: x["model"]),
        "pricing": active_pricing,
        "custom_pricing": custom_pricing,
        "synced_catalog": catalog,
        "sync_status": {
            "source": remote_info.get("source"),
            "fetched_at": remote_info.get("fetched_at"),
            "count": int(remote_info.get("count") or 0),
            "error": remote_info.get("sync_error"),
        },
    }


def format_summary_text(payload: dict[str, Any]) -> str:
    sel = payload.get("selected")
    gt = payload.get("global_totals", {})
    if not sel:
        return "No Antigravity transcript logs with token counts were found yet."
    return (
        f"Token Cost Summary — {sel['title']} ({sel['conversation_id'][:8]}):\n"
        f"- Steps logged: {sel['step_count']}\n"
        f"- Uncached input: {sel['input_tokens']:,} tokens (${sel['input_cost_usd']:.4f})\n"
        f"- Cache read: {sel['cache_read_tokens']:,} tokens (${sel['cache_cost_usd']:.4f})\n"
        f"- Output: {sel['output_tokens']:,} tokens (${sel['output_cost_usd']:.4f})\n"
        f"- Session subtotal: ${sel['total_cost_usd']:.4f}\n"
        f"- All local sessions ({gt.get('conversations', 0)}): ${gt.get('total_cost_usd', 0):.4f}"
    )


def app_html() -> str:
    html_path = Path(os.environ.get("TOKEN_COST_APP_HTML", str(DEFAULT_HTML_PATH)))
    if not html_path.exists():
        return "<!doctype html><html><body><p>Missing built UI bundle at ui/app.html.</p></body></html>"
    return html_path.read_text(encoding="utf-8")


def _tool_result(text: str, structured: dict[str, Any], is_error: bool = False) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": text}],
        "structuredContent": structured,
        "isError": is_error,
    }


def open_token_cost(conversation_id: str | None = None, limit: int = 40) -> dict[str, Any]:
    payload = collect_usage(conversation_id=conversation_id, limit=limit)
    return _tool_result(format_summary_text(payload), payload)


def app_get_usage(conversation_id: str | None = None, limit: int = 50) -> dict[str, Any]:
    payload = collect_usage(conversation_id=conversation_id, limit=limit)
    return _tool_result("Refreshed token usage.", payload)


def app_sync_pricing(conversation_id: str | None = None) -> dict[str, Any]:
    payload = collect_usage(conversation_id=conversation_id, limit=50, force_sync=True)
    return _tool_result("Synced model pricing catalog.", payload)


def app_save_pricing(
    pricing: dict[str, dict[str, float]],
    conversation_id: str | None = None,
) -> dict[str, Any]:
    save_custom_pricing(pricing)
    payload = collect_usage(conversation_id=conversation_id, limit=50)
    return _tool_result("Saved custom pricing rates.", payload)


def get_token_cost_summary(conversation_id: str | None = None) -> dict[str, Any]:
    payload = collect_usage(conversation_id=conversation_id, limit=20)
    return _tool_result(
        format_summary_text(payload),
        {
            "selected": payload.get("selected"),
            "global_totals": payload.get("global_totals"),
        },
    )


TOOLS: list[dict[str, Any]] = [
    {
        "name": "open_token_cost",
        "title": "Token Cost",
        "description": (
            "Inspect per-step and per-conversation token usage (uncached input, cache read, output) "
            "and estimated API-equivalent cost from local Antigravity transcripts."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "conversation_id": {"type": ["string", "null"]},
                "limit": {"type": "integer", "default": 40},
            },
        },
        "_meta": {
            "ui": {"resourceUri": APP_URI},
            "com.google.antigravity/ui": {
                "entrypoints": [
                    {"type": "aux_pane", "title": "Token Cost"},
                    {"type": "global", "title": "Token Cost"},
                ]
            },
        },
    },
    {
        "name": "app_get_usage",
        "title": "Refresh token usage",
        "description": "App-only tool to refresh live token usage from local transcripts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "conversation_id": {"type": ["string", "null"]},
                "limit": {"type": "integer", "default": 50},
            },
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "app_sync_pricing",
        "title": "Sync live model pricing",
        "description": "App-only tool to sync latest published model rates from models.dev.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "conversation_id": {"type": ["string", "null"]},
            },
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "app_save_pricing",
        "title": "Save pricing rates",
        "description": "App-only tool to persist custom per-1M-token pricing overrides.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "pricing": {"type": "object"},
                "conversation_id": {"type": ["string", "null"]},
            },
            "required": ["pricing"],
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "get_token_cost_summary",
        "title": "Get token cost summary",
        "description": "Return a concise text and JSON summary of token usage without opening the UI.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "conversation_id": {"type": ["string", "null"]},
            },
        },
    },
]

RESOURCES: list[dict[str, Any]] = [
    {
        "uri": APP_URI,
        "name": "Token Cost Dashboard",
        "description": "Interactive viewer for Antigravity session token counts and API-equivalent costs.",
        "mimeType": "text/html;profile=mcp-app",
        "_meta": {"ui": {"prefersBorder": False}},
    }
]


def _handle_request(msg: dict[str, Any]) -> dict[str, Any] | None:
    req_id = msg.get("id")
    method = msg.get("method")
    params = msg.get("params") or {}

    if req_id is None:
        return None

    def ok(result: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    def err(code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}

    if method == "initialize":
        proto = params.get("protocolVersion") or "2024-11-05"
        return ok(
            {
                "protocolVersion": proto,
                "capabilities": {
                    "tools": {"listChanged": False},
                    "resources": {"listChanged": False},
                },
                "serverInfo": {"name": "token-cost", "version": "0.2.0"},
            }
        )
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            if name == "open_token_cost":
                return ok(
                    open_token_cost(
                        conversation_id=args.get("conversation_id"),
                        limit=int(args.get("limit") or 40),
                    )
                )
            if name == "app_get_usage":
                return ok(
                    app_get_usage(
                        conversation_id=args.get("conversation_id"),
                        limit=int(args.get("limit") or 50),
                    )
                )
            if name == "app_sync_pricing":
                return ok(app_sync_pricing(conversation_id=args.get("conversation_id")))
            if name == "app_save_pricing":
                return ok(
                    app_save_pricing(
                        pricing=args.get("pricing") or {},
                        conversation_id=args.get("conversation_id"),
                    )
                )
            if name == "get_token_cost_summary":
                return ok(get_token_cost_summary(conversation_id=args.get("conversation_id")))
            return ok(_tool_result(f"Unknown tool: {name}", {}, is_error=True))
        except Exception as exc:
            return ok(_tool_result(f"Tool error: {exc}", {}, is_error=True))
    if method == "resources/list":
        return ok({"resources": RESOURCES})
    if method == "resources/read":
        uri = params.get("uri")
        if uri == APP_URI:
            return ok(
                {
                    "contents": [
                        {
                            "uri": APP_URI,
                            "mimeType": "text/html;profile=mcp-app",
                            "text": app_html(),
                        }
                    ]
                }
            )
        return err(-32002, f"Resource not found: {uri}")

    return err(-32601, f"Method not found: {method}")


def run_stdio() -> None:
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="strict")

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
            continue

        if isinstance(msg, dict):
            resp = _handle_request(msg)
            if resp is not None:
                sys.stdout.write(json.dumps(resp) + "\n")
                sys.stdout.flush()


def main() -> None:
    global DATA_DIR
    parser = argparse.ArgumentParser(description="Antigravity Token Cost MCP server")
    parser.add_argument("--data-dir", type=str, default="", help="Persistent plugin data directory")
    args, _ = parser.parse_known_args()
    if args.data_dir:
        DATA_DIR = Path(args.data_dir)
    run_stdio()


if __name__ == "__main__":
    main()
