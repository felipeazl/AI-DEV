"""Model families offered by each provider (newest stable version per family)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time

from aidw_core.config.catalog import discover_provider_models, load_catalog
from aidw_core.config.paths import CODEX_HOME
from aidw_core.routing.models import (
    EFFORTS, is_unstable_model, model_version_key, opencode_family, parse_model_family,
)

OPENCODE_RETRIES = 3  # retries after the first call
OPENCODE_RETRY_S = 0.5
OPENCODE_TIMEOUT_S = 30
ANTIGRAVITY_FAMILIES = ("carbon", "neon", "hydrogen", "helium")
CLAUDE_FAMILIES = ("opus", "sonnet", "haiku", "fable")
_DISPLAY = {
    "deepseek": "DeepSeek", "glm": "GLM", "gpt": "GPT", "hy": "HY", "kimi": "Kimi",
    "qwen": "Qwen", "minimax": "MiniMax", "claude": "Claude", "step": "Step",
}
_PUBLIC_KEYS = ("family", "label", "model_id", "efforts")


def _public(entry: dict) -> dict:
    return {key: entry.get(key, [] if key == "efforts" else "") for key in _PUBLIC_KEYS}


def _label_from_name(name: str, family: str) -> str:
    text = str(name or "").strip()
    if text:
        words = re.split(r"[\s_/-]+", text)
        kept: list[str] = []
        for word in words:
            if not word:
                continue
            if re.fullmatch(r"\d+(?:\.\d+)*", word):
                continue
            if re.fullmatch(r"[A-Za-z]\d+(?:\.\d+)*", word):
                continue
            cleaned = re.sub(r"\d+(?:\.\d+)*", "", word)
            if len(cleaned) <= 1 and any(ch.isdigit() for ch in word):
                continue
            if cleaned:
                kept.append(cleaned)
        if kept:
            return " ".join(kept)
    words = []
    for token in (t for t in family.split("-") if t):
        words.append(_DISPLAY.get(token, token.capitalize()))
    return " ".join(words) or family


def _newest_by_family(entries: list[tuple[str, str, dict]]) -> list[dict]:
    best: dict[str, tuple[tuple[int, ...], str, dict]] = {}
    order: list[str] = []
    for family, version_source, entry in entries:
        version = model_version_key(version_source)
        current = best.get(family)
        if current is None:
            order.append(family)
        if current is None or (version, entry["model_id"]) > (current[0], current[1]):
            best[family] = (version, entry["model_id"], entry)
    return [best[family][2] for family in order if family in best]


def _claude_entries() -> tuple[list[dict], str]:
    catalog = load_catalog()
    entries = []
    for key, model in catalog.items():
        if not isinstance(model, dict) or model.get("provider") != "claude":
            continue
        family = str(model.get("alias") or model.get("model_id") or key).strip().lower()
        if not family:
            continue
        label = family.capitalize()
        entries.append({
            "family": family, "label": label, "name": model.get("name") or label,
            "model_id": model.get("model_id") or family,
            "efforts": [e for e in EFFORTS if e in (model.get("efforts") or [])],
        })
    return entries, "" if entries else "no Claude models in the catalog"


def _codex_entries() -> tuple[list[dict], str]:
    path = CODEX_HOME / "models_cache.json"
    try:
        cache = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        return [], "no ~/.codex/models_cache.json"
    except ValueError:
        return [], "invalid ~/.codex/models_cache.json"
    raw_models = cache.get("models") if isinstance(cache, dict) else cache
    if not isinstance(raw_models, list):
        return [], "no models in ~/.codex/models_cache.json"
    grouped: list[tuple[str, str, dict]] = []
    for model in raw_models:
        if not isinstance(model, dict):
            continue
        slug = str(model.get("slug") or "").strip()
        if not slug or is_unstable_model(slug):
            continue
        visibility = model.get("visibility", "list")
        if visibility != "list":
            continue
        levels = model.get("supported_reasoning_levels") or []
        efforts = [(x.get("effort") if isinstance(x, dict) else str(x)) for x in levels]
        efforts = [e for e in EFFORTS if e in efforts] or list(EFFORTS)
        family, _ = parse_model_family(slug)
        label = family.replace("-", " ").capitalize()
        grouped.append((family, slug, {
            "family": family, "label": label, "name": label, "model_id": slug, "efforts": efforts,
        }))
    entries = _newest_by_family(grouped)
    return entries, "" if entries else "no visible models in ~/.codex/models_cache.json"


def _antigravity_models() -> tuple[list[dict], str]:
    disc = discover_provider_models("gemini", {}, None, chat_provider="gemini", route_provider="antigravity")
    if not disc.get("available"):
        return [], disc.get("reason") or "no authenticated Antigravity model catalog"
    return list(disc.get("models") or []), ""


def _antigravity_entries() -> tuple[list[dict], str]:
    models, reason = _antigravity_models()
    if not models:
        return [], reason or "no authenticated Antigravity model catalog"
    grouped: list[tuple[str, str, dict]] = []
    for model in models:
        slug = str(model.get("slug") or "").strip()
        if not slug or is_unstable_model(slug):
            continue
        low = slug.lower()
        if low.startswith(("claude-", "gpt-", "o1-", "o3-", "o4-")):
            continue
        family, _ = parse_model_family(slug, set(ANTIGRAVITY_FAMILIES))
        if family not in ANTIGRAVITY_FAMILIES:
            continue
        label = family.capitalize()
        entry = {
            "family": family, "label": label, "name": label, "model_id": slug,
            "efforts": [e for e in EFFORTS if e in (model.get("efforts") or [])],
        }
        if isinstance(model.get("effort_ids"), dict):
            entry["effort_ids"] = dict(model["effort_ids"])
        grouped.append((family, slug, entry))
    entries = _newest_by_family(grouped)
    entries.sort(key=lambda entry: ANTIGRAVITY_FAMILIES.index(entry["family"]))
    return entries, "" if entries else "no Antigravity model families in the catalog"


def _parse_opencode_payload(output: str) -> list[dict] | None:
    try:
        payload = json.loads(output)
    except (ValueError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None
    data = payload.get("data")
    return data if isinstance(data, list) else None


def _opencode_entries() -> tuple[list[dict], str]:
    exe = shutil.which("opencode")
    if not exe:
        return [], "OpenCode CLI not found"
    data: list[dict] | None = None
    reason = "`opencode api GET /api/model` returned no models"
    for attempt in range(OPENCODE_RETRIES + 1):
        try:
            result = subprocess.run([exe, "api", "GET", "/api/model"], capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=OPENCODE_TIMEOUT_S)
        except (OSError, subprocess.TimeoutExpired):
            reason = "could not query OpenCode models"
            break
        if result.returncode:
            reason = "`opencode api GET /api/model` failed"
            break
        parsed = _parse_opencode_payload(result.stdout)
        if parsed is None:
            reason = "invalid answer from `opencode api GET /api/model`"
            break
        if parsed:
            data = parsed
            break
        if attempt < OPENCODE_RETRIES:
            time.sleep(OPENCODE_RETRY_S)
    if not data:
        return [], reason
    grouped: list[tuple[str, str, dict]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        if str(item.get("providerID") or "") != "opencode-go":
            continue
        if not item.get("enabled") or item.get("status") != "active":
            continue
        raw_id = str(item.get("id") or "").strip()
        if not raw_id:
            continue
        low = raw_id.lower()
        if "contributor" in low or "free" in low or is_unstable_model(raw_id):
            continue
        family = opencode_family(raw_id)
        variant_ids = []
        for variant in item.get("variants") or []:
            vid = variant.get("id") if isinstance(variant, dict) else variant
            if isinstance(vid, str):
                variant_ids.append(vid)
        efforts = [e for e in EFFORTS if e in variant_ids]
        model_id = raw_id if raw_id.startswith("opencode-go/") else f"opencode-go/{raw_id}"
        label = _label_from_name(str(item.get("name") or ""), family)
        grouped.append((family, raw_id, {
            "family": family, "label": label, "name": label, "model_id": model_id, "efforts": efforts,
        }))
    entries = sorted(_newest_by_family(grouped), key=lambda entry: entry["label"].lower())
    return entries, "" if entries else reason


_HANDLERS = {
    "claude": _claude_entries,
    "codex": _codex_entries,
    "antigravity": _antigravity_entries,
    "gemini": _antigravity_entries,
    "opencode": _opencode_entries,
}


def family_entries(provider: str) -> tuple[list[dict], str]:
    """Rich family entries (also name/effort_ids) used by routing; never raises."""
    name = str(provider or "").strip().lower()
    handler = _HANDLERS.get(name)
    if handler is None:
        return [], f"unknown provider {provider!r}"
    try:
        return handler()
    except Exception as exc:  # the catalog must never break the caller
        return [], f"could not read {name} models ({type(exc).__name__})"


def provider_families(provider: str) -> tuple[list[dict], str]:
    """Families of one provider with the newest stable model of each, or a reason when empty."""
    entries, reason = family_entries(provider)
    return [_public(entry) for entry in entries], reason


def _capability_models(models) -> list[dict]:
    out: list[dict] = []
    for model in models or []:
        if isinstance(model, str):
            slug, efforts = model, []
        elif isinstance(model, dict):
            slug = model.get("slug") or model.get("id") or model.get("model") or ""
            efforts = model.get("efforts")
            if efforts is None:
                efforts = []
                for option in model.get("options") or []:
                    if isinstance(option, dict) and option.get("id") in (
                            "effort", "reasoningEffort", "thought_level", "variant"):
                        efforts = option.get("values") or []
                        break
        else:
            continue
        slug = str(slug or "").strip()
        if not slug:
            continue
        out.append({"slug": slug, "efforts": [e for e in EFFORTS if e in (efforts or [])]})
    return out


def families_from_capability(provider: str, models) -> list[dict]:
    """Families from a T3 capabilities provider's model list."""
    name = str(provider or "").strip().lower()
    grouped: list[tuple[str, str, dict]] = []
    for model in _capability_models(models):
        slug = model["slug"]
        if is_unstable_model(slug):
            continue
        low = slug.lower()
        if name == "claude":
            family, _ = parse_model_family(slug, set(CLAUDE_FAMILIES))
            if family not in CLAUDE_FAMILIES:
                continue
            label = family.capitalize()
        elif name == "codex":
            if low.startswith(("claude-", "gemini-", "o1-", "o3-", "o4-")):
                continue
            family, _ = parse_model_family(slug)
            label = family.replace("-", " ").capitalize()
        elif name in ("antigravity", "gemini"):
            if low.startswith(("claude-", "gpt-", "o1-", "o3-", "o4-")):
                continue
            family, _ = parse_model_family(slug, set(ANTIGRAVITY_FAMILIES))
            if family not in ANTIGRAVITY_FAMILIES:
                continue
            label = family.capitalize()
        elif name == "opencode":
            raw = slug.rsplit("/", 1)[-1]
            if "contributor" in raw.lower() or "free" in raw.lower():
                continue
            family = opencode_family(raw)
            label = _label_from_name("", family)
        else:
            return []
        grouped.append((family, slug, {
            "family": family, "label": label, "name": label, "model_id": slug,
            "efforts": list(model["efforts"]),
        }))
    return _newest_by_family(grouped)
