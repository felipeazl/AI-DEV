"""Model families and the T3 capabilities snapshot."""

import json
import re
from pathlib import Path

from aidw_core.routing.host import T3_PROVIDER_MAP

EFFORTS = ("low", "medium", "high", "xhigh", "max")
FOREIGN_GEMINI_PREFIXES = ("claude-", "gpt-", "o1-", "o3-", "o4-")
VENDOR_PREFIXES = frozenset({"claude", "gpt", "gemini", "openai", "anthropic", "google"})
VERSION_RE = re.compile(r"^\d+(?:\.\d+)*$")
UNSTABLE_RE = re.compile(r"(?:^|[-./])(?:alpha|beta|rc|preview|nightly|dev|experimental|canary)(?:[-.\d]|$)")


def parse_model_family(slug: str, known_families: set[str] | None = None) -> tuple[str, tuple[int, ...]]:
    """(family, version) of a model slug, whether the version comes before or after the family:
    `claude-opus-5-5` -> (`opus`, (5, 5)), `gpt-6.2-sol` -> (`sol`, (6, 2))."""
    s = slug.strip().lower()
    known = {k.lower() for k in (known_families or set())}
    if s in known:
        return s, ()
    words, version = [], []
    for token in (t for t in s.split("-") if t):
        if VERSION_RE.match(token):
            version.extend(int(x) for x in token.split("."))
        else:
            words.append(token)
    family = next((w for w in reversed(words) if w in known), None)
    family = family or next((w for w in words if w not in VENDOR_PREFIXES), s)
    return family, tuple(version)


def opencode_family(model_id: str) -> str:
    """OpenCode Go model id without the version: `kimi-k3.1-pro-fast` -> `kimi-pro-fast`."""
    raw = str(model_id).strip().lower().rsplit("/", 1)[-1]
    parts = []
    for token in (t for t in raw.split("-") if t):
        if re.fullmatch(r"[a-z]?\d+(?:\.\d+)*", token):
            continue
        parts.append(re.sub(r"^([a-z]{2,})\d+(?:\.\d+)*$", r"\1", token))
    return "-".join(parts) or raw


def newest_model(models: list[dict], provider: str, family: str) -> dict | None:
    """The newest stable model of `family` among the ones a T3 provider offers."""
    found = []
    for model in models:
        low = model["slug"].lower()
        if UNSTABLE_RE.search(low):
            continue
        if provider == "opencode":
            if not low.startswith("opencode-go/") or opencode_family(low) != family:
                continue
        elif provider == "gemini" and low.startswith(FOREIGN_GEMINI_PREFIXES):
            continue
        elif parse_model_family(low, {family})[0] != family:
            continue
        found.append(model)
    return max(found, key=lambda m: ([int(n) for n in re.findall(r"\d+", m["slug"])], m["slug"]), default=None)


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
