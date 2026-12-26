"""Model family and capability normalization."""

import json
import re
from pathlib import Path

from aidw_core.routing.complexity import T3_PROVIDER_MAP

EFFORTS = ("low", "medium", "high", "xhigh", "max")

MODEL_VERSION_TOKEN_RE = re.compile(r"^\d+(?:\.\d+)*$")
MODEL_VENDOR_PREFIXES = frozenset({"claude", "gpt", "gemini", "openai", "anthropic", "google"})
FOREIGN_GEMINI_PREFIXES = ("claude-", "gpt-", "o1-", "o3-", "o4-")
T3_FLASH_PROVIDER = "opencode"
T3_FLASH_VARIANT = "high"
CLI_EFFORTS = ("high", "max")  # a CLI worker starts on the first and moves to the last after consecutive failures


def parse_model_family(slug: str, known_families: set[str] | None = None) -> tuple[str, tuple[int, ...]]:
    """Extracts (family, version_tuple) from a model slug regardless of whether the version precedes or follows
    the family:
      `claude-opus-5-5` → (`opus`, (5, 5)), `claude-sonnet-4-6` → (`sonnet`, (4, 6)),
      `gpt-6.2-sol` → (`sol`, (6, 2)), `gemini-4-neon` → (`neon`, (4,)),
      `gpt-6.3-astra` → (`astra`, (6, 3)), `gpt-reserve` → (`reserve`, ()), `opus` → (`opus`, ())."""
    s = slug.strip().lower()
    known = {k.lower() for k in (known_families or set())}
    if s in known:
        return s, ()
    parts = [tok for tok in s.split("-") if tok]
    ver_nums: list[int] = []
    words: list[str] = []
    for tok in parts:
        if MODEL_VERSION_TOKEN_RE.match(tok):
            ver_nums.extend(int(x) for x in tok.split("."))
        else:
            words.append(tok)
    ver = tuple(ver_nums)
    if known:
        for tok in reversed(words):
            if tok in known:
                return tok, ver
    non_vendor = [w for w in words if w not in MODEL_VENDOR_PREFIXES]
    if non_vendor:
        return non_vendor[0], ver
    return s, ver


def load_capabilities(path: str | Path | None) -> dict | None:
    """Reads a capabilities JSON (either T3 `orchestrator_capabilities` output or a simple `{providers: {...}}`
    snapshot for tests/scripts) and normalizes it to `{provider: {available, provider_instance_id, models}}`."""
    if not path:
        return None
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    raw = data.get("providers", data) if isinstance(data, dict) else data
    out: dict[str, dict] = {}
    if isinstance(raw, list):
        pairs = [(item.get("provider") or item.get("providerInstanceId") or "", item)
                 for item in raw if isinstance(item, dict)]
        default_avail: bool | None = True
    elif isinstance(raw, dict):
        pairs = [(k, item) for k, item in raw.items() if isinstance(item, dict)]
        default_avail = None
    else:
        return out
    for raw_key, item in pairs:
        key = T3_PROVIDER_MAP.get(str(raw_key).lower())
        if not key:
            continue
        models = []
        opt_name = str(item.get("effort_option") or "")
        for m in item.get("models") or []:
            slug = m if isinstance(m, str) else (m.get("id") or m.get("slug") or m.get("model"))
            if not slug:
                continue
            effs = m.get("efforts") if isinstance(m, dict) else None
            if key == "opencode" and isinstance(m, dict) and m.get("options"):
                variants = next((opt for opt in m["options"] if isinstance(opt, dict) and opt.get("id") == "variant"), {})
                effs = variants.get("values") or []
                opt_name = "variant"
            if key != "opencode" and not effs and isinstance(m, dict):
                for opt in m.get("options") or []:
                    if isinstance(opt, dict) and opt.get("id") in ("effort", "reasoningEffort", "thought_level", "variant"):
                        opt_name = opt_name or str(opt.get("id"))
                        effs = opt.get("values") or []
                        break
            # OpenCode Go calls this option `variant`; retain `high` so routing can
            # validate it instead of treating an unqualified model as usable.
            effs = effs or (m.get("variants") if isinstance(m, dict) else []) or []
            models.append({"slug": str(slug), "efforts": [e for e in effs if e in EFFORTS]})
        avail = bool(item.get("canRunChildTask",
                              item.get("available", default_avail if default_avail is not None else bool(models))))
        out[key] = {"available": avail, "provider_instance_id": item.get("providerInstanceId") or key,
                    "models": models, "reason": item.get("reason") or "", "effort_option": opt_name,
                    "cross_provider": item.get("canRunCrossProviderChildTask", data.get("canRunCrossProviderChildTask") if isinstance(data, dict) else None)}
    return out


def resolve_t3_flash_capability(capabilities: dict | None, source: str = "T3 capabilities") -> dict:
    """Resolve the newest stable OpenCode Go DeepSeek Flash from live capabilities.

    T3 is deliberately not part of the native provider catalog. A missing
    capability, family, or `high` variant is an error: routing must never
    silently substitute Fast, Gemini, or a static catalog entry.
    """
    cap = (capabilities or {}).get(T3_FLASH_PROVIDER)
    if not isinstance(cap, dict) or not cap.get("available"):
        reason = cap.get("reason") if isinstance(cap, dict) else ""
        return {"available": False, "reason": reason or f"{source} do not expose OpenCode"}
    candidates: list[tuple[tuple[int, ...], str, dict]] = []
    for model in cap.get("models") or []:
        slug = str(model.get("slug") or "")
        low = slug.lower()
        # Fast and prerelease IDs are distinct families.
        if not re.fullmatch(r"opencode-go/deepseek-v\d+(?:\.\d+)*-flash", low):
            continue
        version = tuple(int(v) for v in re.findall(r"\d+", low))
        candidates.append((version, slug, model))
    if not candidates:
        return {"available": False, "reason": f"{source} do not expose a stable OpenCode DeepSeek Flash model"}
    _, model_id, model = max(candidates, key=lambda item: (item[0], item[1]))
    if T3_FLASH_VARIANT not in (model.get("efforts") or []):
        return {"available": False,
                "reason": f"{model_id} does not advertise variant {T3_FLASH_VARIANT!r}"}
    efforts = [effort for effort in CLI_EFFORTS if effort in (model.get("efforts") or [])]
    return {
        "available": True,
        "reason": "",
        "tiers": {"fast": {"family": "deepseek-flash", "model_id": model_id, "label": "deepseek-flash",
                           "name": "DeepSeek Flash", "variant": T3_FLASH_VARIANT, "efforts": efforts}},
        "t3_provider": cap.get("provider_instance_id") or T3_FLASH_PROVIDER,
        "effort_option": "variant",
        "variant": T3_FLASH_VARIANT,
    }


