"""Discover provider models and resolve catalog tiers and equivalents."""

from __future__ import annotations

import json
import re
import os
import shutil
import subprocess
from functools import cache
from pathlib import Path

from aidw_core.config.base import load_toml
from aidw_core.config.defaults import EXECUTION_PROVIDERS, PROVIDER_LABEL, TIERS
from aidw_core.config.paths import CODEX_HOME, GEMINI_HOME, MCP_CATALOG_FILE, MODELS_FILE
from aidw_core.routing.models import EFFORTS, FOREIGN_GEMINI_PREFIXES, parse_model_family


def load_catalog() -> dict[str, dict]:
    return load_toml(MODELS_FILE).get("models", {})


def load_provider_ruler(cfg: dict | None = None) -> dict[str, dict]:
    """Model family ruler per provider (config/models.toml [providers.*] + user overrides in aidw.config.toml
    [models.<provider>]). Each provider declares families per tier (top/mid/fast) and chat_only families."""
    raw = load_toml(MODELS_FILE).get("providers", {}) if MODELS_FILE.exists() else {}
    ruler: dict[str, dict] = {}
    for p in EXECUTION_PROVIDERS:
        entry = raw.get(p, {})
        tiers = {t: str(v).strip().lower() for t, v in (entry.get("tiers") or {}).items() if v}
        chat_only = [str(x).strip().lower() for x in (entry.get("chat_only") or []) if str(x).strip()]
        ruler[p] = {
            "label": entry.get("label") or PROVIDER_LABEL.get(p, p),
            "t3_provider": entry.get("t3_provider") or p,
            "effort_option": entry.get("effort_option") or "effort",
            "self_resolving": bool(entry.get("self_resolving", False)),
            "tiers": tiers,
            "chat_only": chat_only,
        }
    for p, over in ((cfg or {}).get("models") or {}).items():
        if p not in ruler or not isinstance(over, dict):
            continue
        for t in TIERS:
            if t in over and isinstance(over[t], str) and over[t].strip():
                ruler[p]["tiers"][t] = over[t].strip().lower()
        if isinstance(over.get("chat_only"), list):
            ruler[p]["chat_only"] = [str(x).strip().lower() for x in over["chat_only"] if str(x).strip()]
    return ruler


def codex_cached_models() -> list[dict]:
    """Full model entries from ~/.codex/models_cache.json (slug + supported efforts), or [] when absent."""
    try:
        cache = json.loads((CODEX_HOME / "models_cache.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    out = []
    for m in cache.get("models", []):
        slug = m.get("slug")
        if not slug:
            continue
        levels = m.get("supported_reasoning_levels") or []
        efforts = [x.get("effort") if isinstance(x, dict) else str(x) for x in levels]
        efforts = [e for e in efforts if e in EFFORTS]
        out.append({"slug": slug, "efforts": efforts or list(EFFORTS)})
    return out


def codex_available_models() -> set[str]:
    return {m["slug"] for m in codex_cached_models()}


def _gemini_group_models(entries: list[tuple[str, list[str]]]) -> list[dict]:
    """Group Gemini effort-qualified IDs; only IDs observed locally enter ``effort_ids``."""
    grouped: dict[str, dict] = {}
    for slug, declared_efforts in entries:
        base, effort = slug, ""
        for candidate in EFFORTS:
            suffix = f"-{candidate}"
            if slug.endswith(suffix):
                base, effort = slug[:-len(suffix)], candidate
                break
        model = grouped.setdefault(base, {"slug": base, "efforts": [], "effort_ids": {}})
        if effort:
            model["efforts"].append(effort)
            model["effort_ids"][effort] = slug
        else:
            model["efforts"].extend(e for e in declared_efforts if e in EFFORTS)
    models = []
    for model in grouped.values():
        model["efforts"] = [e for e in EFFORTS if e in model["efforts"]]
        if not model["effort_ids"]:
            model.pop("effort_ids")
        models.append(model)
    return models


def antigravity_model_label(model_id: str, effort: str = "") -> str:
    """The name `invoke_subagent` takes for a model ID: `gemini-4-neon-medium` -> `Gemini Neon (Medium)`."""
    base = model_id
    for candidate in EFFORTS:
        if model_id.endswith(f"-{candidate}"):
            base, effort = model_id[:-len(candidate) - 1], candidate
            break
    family = " ".join(w.capitalize() for w in base.split("-")[1:] if not w[:1].isdigit())
    level = "XHigh" if effort == "xhigh" else effort.capitalize()
    return f"Gemini {family}" + (f" ({level})" if level else "")


def parse_agy_models(output: str) -> list[dict]:
    """Read the tab-separated Gemini IDs, excluding status messages and other providers."""
    entries = []
    for line in output.splitlines():
        slug, sep, _ = line.partition("\t")
        if sep and slug.startswith("gemini-") and len(slug.split()) == 1:
            entries.append((slug.strip(), []))
    return _gemini_group_models(entries)


@cache
def _gemini_agy_models() -> list[dict]:
    """Probe at most once per CLI process, including when the CLI times out."""
    exe = shutil.which("agy")
    if not exe:
        return []
    try:
        result = subprocess.run([exe, "models"], capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=20, check=True)
    except (OSError, subprocess.SubprocessError):
        return []
    return parse_agy_models(result.stdout)


def discover_provider_models(provider: str, catalog: dict, capabilities: dict | None = None,
                             chat_provider: str = "claude", route_provider: str = "") -> dict:
    """Discovers the live available models for `provider` without assuming IDs that are not in the environment."""
    if capabilities is not None and provider in capabilities:
        cap = capabilities[provider]
        avail = bool(cap.get("available"))
        return {"provider": provider, "available": avail, "source": "capabilities",
                "provider_instance_id": cap.get("provider_instance_id") or provider,
                "effort_option": cap.get("effort_option") or "",
                "reason": cap.get("reason") or ("" if avail else f"{provider}: unavailable in capabilities"),
                "models": list(cap.get("models") or [])}
    if provider == "claude":
        models = [{"slug": m["model_id"], "efforts": list(m.get("efforts") or []), "key": k, "name": m["name"],
                   "label": m.get("label") or m["model_id"]}
                  for k, m in catalog.items() if m.get("provider") == "claude"]
        avail = provider == chat_provider or bool(shutil.which("claude"))
        return {"provider": "claude", "available": avail, "source": "aliases",
                "provider_instance_id": "claudeAgent",
                "reason": "" if avail else "claude CLI not found in PATH", "models": models}
    if provider == "codex":
        cached = codex_cached_models()
        if cached:
            return {"provider": "codex", "available": True, "source": "codex-cache",
                    "provider_instance_id": "codex", "reason": "", "models": cached}
        if provider == chat_provider:
            models = [{"slug": m["model_id"], "efforts": list(m.get("efforts") or []), "key": k, "name": m["name"],
                       "label": m.get("label") or m["model_id"]}
                      for k, m in catalog.items() if m.get("provider") == "codex"]
            return {"provider": "codex", "available": True, "source": "catalog-fallback",
                    "provider_instance_id": "codex", "reason": "no ~/.codex/models_cache.json; using catalog fallback",
                    "models": models}
        return {"provider": "codex", "available": False, "source": "none", "provider_instance_id": "codex",
                "reason": "no ~/.codex/models_cache.json (authenticate Codex or pass --capabilities)", "models": []}
    if provider == "gemini":
        # Outside T3: read an authenticated local Gemini model cache (or AIDW_GEMINI_MODELS env list);
        # never assume model IDs without an authenticated catalog.
        cache_file = GEMINI_HOME / "models_cache.json"
        if cache_file.is_file():
            try:
                raw = json.loads(cache_file.read_text(encoding="utf-8"))
                raw_entries = raw.get("models", raw) if isinstance(raw, dict) else raw
                entries: list[tuple[str, list[str]]] = []
                for item in raw_entries if isinstance(raw_entries, list) else []:
                    if not isinstance(item, (str, dict)):
                        continue
                    slug = item if isinstance(item, str) else (item.get("id") or item.get("slug") or item.get("name"))
                    if isinstance(slug, str) and slug.strip():
                        effs = (item.get("efforts") if isinstance(item, dict) else None) or ["low", "medium", "high"]
                        if isinstance(effs, list):
                            entries.append((slug.strip(), effs))
                models = _gemini_group_models(entries)
                if models:
                    return {"provider": "gemini", "available": True, "source": "gemini-cache",
                            "provider_instance_id": "antigravity", "reason": "", "models": models}
            except (OSError, ValueError):
                pass
        env_models = [s.strip() for s in (os.environ.get("AIDW_GEMINI_MODELS") or "").split(",") if s.strip()]
        if env_models:
            return {"provider": "gemini", "available": True, "source": "gemini-env",
                    "provider_instance_id": "antigravity", "reason": "",
                    "models": _gemini_group_models([(s, ["low", "medium", "high"]) for s in env_models])}
        if (chat_provider == "gemini" or (route_provider or "").strip().lower() in ("antigravity", "gemini")) \
                and GEMINI_HOME == Path.home() / ".gemini":
            models = _gemini_agy_models()
            if models:
                return {"provider": "gemini", "available": True, "source": "agy-models",
                        "provider_instance_id": "antigravity", "reason": "", "models": models}
        return {"provider": "gemini", "available": False, "source": "none", "provider_instance_id": "antigravity",
                "reason": "no authenticated Gemini catalog (check agy models, GEMINI_HOME/models_cache.json or AIDW_GEMINI_MODELS)",
                "models": []}
    return {"provider": provider, "available": False, "source": "none", "provider_instance_id": provider,
            "reason": f"no authenticated {provider} catalog (pass --capabilities)", "models": []}


def resolve_provider_models(provider: str, cfg: dict, catalog: dict, capabilities: dict | None = None,
                            chat_provider: str = "claude", route_provider: str = "") -> dict:
    """Applies the provider's family ruler to its discovered catalog: resolves top/mid/fast to the newest version
    of each declared family, keeps chat_only families out of agents, and reports any unknown/new family."""
    ruler = load_provider_ruler(cfg)[provider]
    disc = discover_provider_models(provider, catalog, capabilities, chat_provider, route_provider)
    tier_fams = ruler["tiers"]
    chat_only = set(ruler["chat_only"])
    known = set(tier_fams.values()) | chat_only
    by_family: dict[str, list[tuple[tuple[int, ...], dict]]] = {}
    for m in disc["models"]:
        slug_low = m["slug"].strip().lower()
        if provider == "gemini" and slug_low.startswith(FOREIGN_GEMINI_PREFIXES):
            continue
        slug_tokens = set(slug_low.split("-"))
        hit_chat_only = next((c for c in ruler["chat_only"] if c in slug_tokens), None)
        if hit_chat_only:
            by_family.setdefault(hit_chat_only, []).append(((), m))
            continue
        fam, ver = parse_model_family(m["slug"], known)
        by_family.setdefault(fam, []).append((ver, m))
    for entries in by_family.values():
        entries.sort(key=lambda item: (item[0], item[1]["slug"]), reverse=True)

    resolved_tiers: dict[str, dict | None] = {}
    for tier in TIERS:
        fam = tier_fams.get(tier)
        if not fam or fam in chat_only:
            resolved_tiers[tier] = None
            continue
        best = by_family.get(fam, [None])[0]
        if best is None:
            resolved_tiers[tier] = None
            continue
        _, m = best
        cat_match = next((v for v in catalog.values()
                          if v.get("provider") == provider and v.get("model_id") == m["slug"]), None)
        resolved = {
            "family": fam,
            "model_id": m["slug"],
            "label": m.get("label") or (cat_match.get("label") if cat_match else f"{provider}-{fam}"),
            "name": m.get("name") or (cat_match.get("name") if cat_match else f"{provider.capitalize()} {fam.capitalize()}"),
            "efforts": m.get("efforts", list(cat_match.get("efforts", [])) if cat_match else []),
        }
        if provider == "gemini" and m.get("effort_ids"):
            resolved["effort_ids"] = dict(m["effort_ids"])
        resolved_tiers[tier] = resolved

    chat_only_models = [m["slug"] for fam in ruler["chat_only"] for _, m in by_family.get(fam, [])]
    unknown_families = {fam: [m["slug"] for _, m in entries]
                        for fam, entries in sorted(by_family.items())
                        if fam not in set(tier_fams.values()) and fam not in chat_only}
    return {
        "provider": provider,
        "label": ruler["label"],
        "t3_provider": disc.get("provider_instance_id") or ruler["t3_provider"],
        "effort_option": disc.get("effort_option") or ruler["effort_option"],
        "available": disc["available"],
        "source": disc["source"],
        "reason": disc["reason"],
        "ruler": tier_fams,
        "tiers": resolved_tiers,
        "implementation_models": [m for m in disc["models"] if provider == "gemini"
                                  and re.fullmatch(r"gemini-(?:[0-9.]+-)?helium", m["slug"])],
        "chat_only": {"families": ruler["chat_only"], "models": chat_only_models},
        "unknown_families": unknown_families,
    }


def load_mcp_catalog() -> dict[str, dict]:
    return load_toml(MCP_CATALOG_FILE).get("servers", {}) if MCP_CATALOG_FILE.exists() else {}


def tier_model(catalog: dict, provider: str, tier: str) -> str | None:
    """The provider's first model with the tier; on Codex, only those enabled for the account."""
    available = codex_available_models() if provider == "codex" else set()
    candidates = [k for k, m in catalog.items() if m.get("provider") == provider and tier in m.get("tiers", [])]
    for key in candidates:
        if not available or catalog[key]["model_id"] in available:
            return key
    return candidates[0] if candidates else None


def equivalent_model(catalog: dict, key: str, provider: str, fallback_tier: str = "mid") -> str | None:
    """The provider's model that matches `key` from another provider, by tier (Opus → top, Sonnet → mid,
    Haiku → fast): the same per-tier model table serves Claude and Codex. Without a tier (e.g. Fable), the
    role's tier."""
    m = catalog[key]
    if m["provider"] == provider:
        return key
    return tier_model(catalog, provider, (m.get("tiers") or [fallback_tier])[0])
