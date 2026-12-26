"""Resolve MCP servers and render role-specific configuration."""

from __future__ import annotations



from aidw_core.config.defaults import DEFAULT_AGENTS
from aidw_core.config.paths import IS_WINDOWS
from aidw_core.config.catalog import load_mcp_catalog
from aidw_core.infra.report import Report


def mcp_for_role(servers: dict, role: str) -> dict:
    return {k: s for k, s in servers.items() if not s.get("agents") or role in s["agents"]}


def resolve_mcp(cfg: dict, rep: Report) -> dict[str, dict]:
    catalog = load_mcp_catalog()
    servers = {}
    for key in cfg["mcp"]["enabled"]:
        s = catalog.get(key)
        if s is None:
            rep.error(f"MCP {key!r} enabled but it does not exist in config/mcp.toml")
            continue
        if s.get("type") == "stdio" and not s.get("command"):
            rep.error(f"config/mcp.toml: {key} (stdio) without `command`")
        elif s.get("type") == "http" and not s.get("url"):
            rep.error(f"config/mcp.toml: {key} (http) without `url`")
        elif s.get("type") not in ("stdio", "http"):
            rep.error(f"config/mcp.toml: {key} with invalid type {s.get('type')!r}")
        for role in s.get("agents", []):
            if role not in DEFAULT_AGENTS:
                rep.warn(f"config/mcp.toml: {key} names an unknown role {role!r}")
        servers[key] = s
    return servers


def mcp_agent_section(servers: dict, role: str) -> str:
    mine = mcp_for_role(servers, role)
    if not mine:
        return "## MCP tools\n\nNo MCP servers of the AiDW catalog are available for your role."
    rows = ["| Server | Use when |", "|---|---|"]
    rows += [f"| {s['name']} (`{k}`) | {s['use_when']} |" for k, s in mine.items()]
    return "\n".join([
        "## MCP tools", "",
        "Use a server when the task names it. Use one the task does not name only when its "
        "\"use when\" clearly applies and the task cannot be done well without it — and say so in "
        "your result. Report in the result which servers you used and why.",
        "", *rows,
    ])


def mcp_orchestrator_section(servers: dict, resolved: dict) -> str:
    if not servers:
        return "## MCP tools\n\nNo MCP servers enabled."
    rows = ["| Server | Triggers | Agents |", "|---|---|---|"]
    for key, s in servers.items():
        agents = ", ".join(f"`{resolved[r]['name']}`" for r in s.get("agents", []) if r in resolved) or "all"
        rows.append(f"| {s['name']} (`{key}`) | {'; '.join(s.get('triggers', []))} | {agents} |")
    return "\n".join([
        "## MCP tools", "",
        "Before every delegation, name in the task only the servers whose trigger clearly applies and "
        "that the receiving agent has, with the goal (e.g. \"Use the Playwright MCP to confirm acceptance "
        "criteria 2 and 3\"); if none applies, write \"No MCP tools needed\". Never add one speculatively.",
        "", *rows,
    ])


def opencode_mcp(servers: dict, role: str, demand: str) -> dict:
    """The role's local servers in OpenCode format, for one CLI worker. The ones with a login (OAuth) stay with the
    chat: a worker has nobody to sign in."""
    out = {}
    for key, s in mcp_for_role(servers, role).items():
        if s["type"] != "stdio":
            continue
        command = [s["command"], *s.get("args", []), *(a.replace("{demand}", demand) for a in s.get("worker_args", []))]
        if IS_WINDOWS and s["command"] in ("npx", "npm"):
            command = ["cmd", "/c", *command]
        out[key] = {"type": "local", "command": command, **({"environment": dict(s["env"])} if s.get("env") else {})}
    return out


def codex_mcp_table(s: dict) -> dict:
    """A catalog server in Codex format. On Windows npx is a .cmd: it runs via cmd /c."""
    if s["type"] == "http":
        return {"url": s["url"]}
    command, args = s["command"], list(s.get("args", []))
    if IS_WINDOWS and command in ("npx", "npm"):
        command, args = "cmd", ["/c", s["command"], *args]
    table: dict = {"command": command, "args": args}
    if s.get("env"):
        table["env"] = dict(s["env"])
    return table
