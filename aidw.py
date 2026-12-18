#!/usr/bin/env python3
"""AiDW — agentic development environment with an orchestrator and specialized agents.

Usage:
    python aidw.py setup [--reconfigure]   # prerequisites + wizard + apply + doctor
    python aidw.py configure [--defaults]  # wizard only; writes aidw.config.toml
    python aidw.py apply [--dry-run]       # validates config and prompts; writes only the run-time state (.aidw)
    python aidw.py doctor                  # checks everything and says whether the environment is ready
    python aidw.py install [--dry-run]     # AiDW in any folder in Claude (aidw plugin): the product
    python aidw.py uninstall [--dry-run]   # removes only what install added
    python aidw.py install --provider codex|gemini|all   # also in Codex (agents/skills) or Gemini CLI (extension)
    python aidw.py open [--provider codex] [--demand <id>]   # opens the chat in the demand's worktree
    python aidw.py host [--json]           # detects current host (t3-code, claude-code, codex, gemini)
    python aidw.py guard snapshot|check --worktree <wt> --demand <d>   # read-only worktree guard
    python aidw.py worktree create --repo <dir> --demand <id> [--slug s] [--base b] [--pr n]
    python aidw.py worktree list | inspect | remove | cleanup [--closed] [--older-than N] [--prune-build] [--dry-run]
    python aidw.py worktree t3-launch --demand <id> --repo <dir>... | adopt --demand <id>   # T3 Code
    python aidw.py t3 project                                 # the context's T3 Code project
    python aidw.py project detect [--path <dir>] [--json]
    python aidw.py context list | check [<name>] [--upstream] | use <name> | create <name> --description d
    python aidw.py demand set <id> [--step S] [--status active|paused|done] [--note n]   # and show/list
    python aidw.py status [--agents]       # install, demands, worktrees; --agents: agents, models and efforts
    python aidw.py models [--json]         # model family ruler, newest models per provider and unknown families
    python aidw.py route --role <r> --demand <d> [--delivery E1] [--round N]   # provider/model/effort per delegation
    python aidw.py route --session | --report   # session routing table or calibration report across demands
    python aidw.py migrate [--apply]       # one-shot: old (Portuguese / pre-flow-v3) names → current ones
    python aidw.py delegate [--provider claude|codex|gemini] --agent <role|name> --task <file> --demand <dir>

Claude Code is the main platform; on Codex, agents and skills (docs/claude-and-codex.md).
The orchestrator is the chat (`/aidw <text>` in any folder, from the installed plugin); 7 base agents (one per
delegated role) receive their model and effort from `aidw.py route` per delegation. `delegate` runs one agent as
a CLI process (the headless executor), from the definitions `apply`/`install` write under .aidw/.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from datetime import date, datetime
from pathlib import Path

if sys.version_info < (3, 11):
    sys.exit("AiDW requires Python 3.11+ (uses tomllib).")

import tomllib

ROOT = Path(__file__).resolve().parent
CONFIG_FILE = ROOT / "aidw.config.toml"
MODELS_FILE = ROOT / "config" / "models.toml"
MCP_CATALOG_FILE = ROOT / "config" / "mcp.toml"
ROUTING_FILE = ROOT / "orchestrator" / "config" / "routing.toml"
ORCHESTRATOR_MD = ROOT / "orchestrator" / "ORCHESTRATOR.md"
SURVEY_MD = ROOT / "orchestrator" / "SURVEY.md"  # the survey-only orchestrator (`/aidw survey`)
# The modes of `/aidw <mode> <request>` (Codex: `$aidw`), in the order the router lists them. Once the mode is chosen,
# the `aidw` skill reads its file of instructions (`modes/<mode>.md`, next to the skill), rendered from the source here:
# the frontmatter has the title, the summary of the router table, the usage (`args`), the roles a lean mode delegates
# to (`roles`; without it, the whole team and the workflows, as in `go`) and the references it includes whole
# (`inline`); the text before the first heading is the intro. `fix` is `go` started on the short path (`base: go`).
# `None`: written here (`pr-review` is `go` with the request `pr <...>`; `exit` and `diff` are not orchestrator modes).
# The skills a user calls (`aidw: admin` or `user-invocable: true`, without `disable-model-invocation`) are modes too.
ORCH_DIR = ROOT / "orchestrator"
MODE_SOURCES: dict[str, Path | None] = {
    "go": ORCHESTRATOR_MD, "fix": ORCH_DIR / "FIX.md", "survey": SURVEY_MD, "pr-review": None,
    "ask": ORCH_DIR / "ASK.md", "investigate": ORCH_DIR / "INVESTIGATE.md", "card": ORCH_DIR / "CARD.md",
    "kb-review": ORCH_DIR / "KB_REVIEW.md", "refine": ORCH_DIR / "REFINE.md", "explain": ORCH_DIR / "EXPLAIN.md",
    "exit": None, "diff": None,
}
# usage and summary of the modes written here
GENERATED_MODES = {
    "pr-review": ("<PR link or number>", "Reviews someone else's PR (`go`'s workflow `pr-review`): no plan or "
                  "implementation."),
    "exit": ("", "Leaves orchestrator mode, recording where the demand stopped."),
    "diff": ("[repo|exit]", "Moves the session (and the diff panel) to the demand's next repository, or the one named."),
}
TOOL_MODES = ("exit", "diff")  # they do not enter orchestrator mode (nor `session bind`)
# The router's suggestion when the first word is not a mode: the first rule whose pattern the request matches
# (lowercase); the third column is how the router table explains it. A skill mode (e.g. a context's) is suggested
# when the request names it; with nothing else, `go`.
ID_PATTERN = r"(?:\b(?:us|bug|task|card|feat|fix|ref|exp|inv)-[\w-]+|\b\d{3,}\b|/_workitems/edit/\d+)"
ROUTER_RULES: list[tuple[str, str, str]] = [
    ("pr-review", r"pull[-_ ]?request|/pull/\d+|\bpr\b\s*#?\d+|\b(?:review|revis\w*)\b.*\bprs?\b",
     "a PR link, `pr <n>` or \"review the PR\""),
    ("survey", r"\b(?:estimat\w*|estim[ae]\w*|survey|levantamento|story points?|how many points|quantos pontos)\b",
     "an estimate: \"estimate\", story points, a survey"),
    ("refine", r"\b(?:refine\w*|refinement|refinamento|refinar|sprint)\b", "a refinement or a sprint"),
    ("explain", r"\b(?:explain\w*|explica\w*|take over|assumir|entender o card|understand the card)\b",
     "\"explain\", \"take over\" a card or a flow"),
    ("card", r"\b(?:create|draft|write|cri\w*|redig\w*|escrev\w*)\b.*\b(?:card|user story|us|technical debt|"
     r"d[ií]vida t[eé]cnica|work item)\b", "create or draft a User Story or a technical debt"),
    ("kb-review", r"\b(?:review|revis\w*|check|confer\w*)\b.*\b(?:knowledge base|base de conhecimento|kb|notes|notas)\b",
     "review the knowledge base or its notes"),
    ("knowledge", r"\b(?:what do (?:we|you) know|o que (?:a base )?(?:se )?sab\w*|knowledge base|base de conhecimento|"
     r"knowledge)\b", "what the knowledge base knows about a topic"),
    ("context", r"\b(?:contexts?|contextos?)\b", "the AiDW contexts (list, use, create)"),
    ("fix", r"(?=.*\b(?:fix|bug|corrig\w*|ajust\w*|devolv\w*|returned)\b)(?=.*" + ID_PATTERN + ")",
     "a demand that already has code and a bug, a fix or an adjustment"),
    ("investigate", r"\b(?:error|erro|exception|exce[çc][ãa]o|stack ?trace|log|falh\w*|fail\w*|stopped working|"
     r"parou|stuck|travad\w*|preso)\b", "an error, a log, a stack trace or a stuck record"),
    ("ask", r"\?\s*$|^(?:how|what|where|who|why|which|when|does|is|are|can|como|onde|quem|qual|quais|por ?que|"
     r"o que|quando|existe)\b", "a question"),
    ("go", ID_PATTERN, "a card (id or link) or a task to implement"),
]
ORCH_REF_DIR = ROOT / "orchestrator" / "reference"   # read on demand by the orchestrator
POLICIES_DIR = ROOT / "orchestrator" / "policies"
KB_README_TEMPLATE = ROOT / "orchestrator" / "templates" / "knowledge-README.md"  # `context create`
AGENTS_DIR = ROOT / "agents"
SKILLS_DIR = ROOT / "skills"
CONTEXTS_DIR = ROOT / "contexts"
WORKFLOWS_DIR = ROOT / "workflows"

GEN_DIR = ROOT / ".aidw"                       # generated run-time state (apply/install), provider-independent
GEN_AGENTS_DIR = GEN_DIR / "agents"            # each agent's definition (markdown): the headless executor's input
CLAUDE_AGENTS_JSON = GEN_DIR / "claude-agents.json"  # `claude -p --agents` (headless executor, Claude)
RUNTIME_FILE = GEN_DIR / "runtime.json"        # read by the guard and the mods
GEN_REF_DIR = GEN_DIR / "reference"            # default folder of the rendered references (plugins pass their own)

# The old project mode (removed in plan v4, C1): what it generated at the root. Kept only so `apply`/`install`
# remove what AiDW wrote there (remove_project_mode).
CLAUDE_MD = ROOT / "CLAUDE.md"
# A root CLAUDE.md, for `claudeMdExcludes` (glob over the absolute path, without the drive letter)
ROOT_CLAUDE_MD_EXCLUDE = "**/" + ROOT.as_posix().split(":", 1)[-1].lstrip("/") + "/CLAUDE.md"
CLAUDE_SETTINGS = ROOT / ".claude" / "settings.local.json"
CLAUDE_SKILLS = ROOT / ".claude" / "skills"
CLAUDE_SUBAGENTS = ROOT / ".claude" / "agents"
MCP_JSON = ROOT / ".mcp.json"
AGENTS_MD = ROOT / "AGENTS.md"
CODEX_CONFIG = ROOT / ".codex" / "config.toml"
CODEX_RULES = ROOT / ".codex" / "rules" / "aidw.rules"
CODEX_SUBAGENTS = ROOT / ".codex" / "agents"
CODEX_SKILLS = ROOT / ".agents" / "skills"
CODEX_HOME = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
# Global install in Claude (aidw.py install): one plugin per context in a local marketplace.
CLAUDE_HOME = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
USER_SETTINGS = CLAUDE_HOME / "settings.json"
MARKETPLACE_DIR = GEN_DIR / "marketplace"
MARKETPLACE_NAME = "aidw-local"
INSTALL_MANIFEST = GEN_DIR / "install-manifest.json"
PLUGIN_VERSION_BASE = "3.0.0"
# Global install in Codex (aidw.py install --provider codex): AiDW's own files, named `aidw-*`.
CODEX_NS = "aidw-"
CODEX_SKILLS_HOME = Path(os.environ.get("AIDW_CODEX_SKILLS_DIR") or Path.home() / ".agents" / "skills")
CODEX_AGENTS_HOME = CODEX_HOME / "agents"
# Only to clean up old installs (rules, hooks and profile); today's install is agents and skills.
CODEX_GLOBAL_RULES = CODEX_HOME / "rules" / "aidw.rules"
CODEX_HOOKS_FILE = CODEX_HOME / "hooks.json"
CODEX_PROFILE = CODEX_HOME / "aidw.config.toml"
# Global install in Gemini CLI (aidw.py install --provider gemini): Gemini CLI extension.
GEMINI_HOME = Path(os.environ.get("GEMINI_HOME") or Path.home() / ".gemini")
GEMINI_EXT_DIR = Path(os.environ.get("AIDW_GEMINI_EXTENSIONS_DIR") or GEMINI_HOME / "extensions") / "aidw"
READ_ONLY_ROLES = ("planner", "explorer", "researcher", "reviewer", "qa", "documenter")
T3_CAPS_FILE_NAME = "t3-capabilities.json"
GUARD_SNAPSHOT_FILE = "guard-snapshot.json"
# Plugin descriptions enter every session: the guard keeps Claude from using AiDW outside a demand.
PLUGIN_GUARD = "[AiDW] Only inside a demand run by the AiDW orchestrator."
ADMIN_GUARD = "[AiDW] AiDW administration."  # skills with `aidw: admin` (contexts): valid outside a demand

IS_WINDOWS = os.name == "nt"
# Root of the demands' worktrees: short (legacy MSBuild and MAX_PATH) and outside any repository.
DEFAULT_WORKTREE_ROOT = "C:/wt" if IS_WINDOWS else "~/wt"
REGISTRY_FILE = ROOT / "state" / "worktrees.json"   # registry of the demands' worktrees (git is the truth)
CONFIG_STATE_FILE = ROOT / "state" / "config.json"  # local, mutable selections kept out of the user config
GUARD_SCRIPT = ROOT / "aidw_guard.py"               # the plugin's PreToolUse hook
# Build dependencies outside git that the worktree gets by junction (if they exist in the working copy).
DEFAULT_WORKTREE_LINKS = ["packages", "node_modules"]
DEMAND_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}$")
GENERATED_MARK = "Generated by aidw.py"
# Every mark a generated file may carry (the old Portuguese one too): cleanup recognizes them all.
GENERATED_MARKS = (GENERATED_MARK, "Gerado por aidw.py")
DEFAULT_LANGUAGE = "en"   # [ui] language when aidw.config.toml does not set it
# [execution] of the local config (plan v4, sections B and C): the profile and the providers this machine may use.
DEFAULT_EXECUTION_PROFILE = "native"
EXECUTION_PROFILES = ("native", "work", "personal", "custom")
EXECUTION_PROVIDERS = ("claude", "codex", "gemini")
DELEGATED_ROLES = ("planner", "explorer", "researcher", "coder", "reviewer", "qa", "documenter")
TIERS = ("fast", "mid", "top")
TIER_ORDER = {"fast": 0, "mid": 1, "top": 2}
COMPLEXITY_LEVELS = ("light", "standard", "complex")
COMPLEXITY_ORDER = {"light": 0, "standard": 1, "complex": 2}
LEVEL_ALIASES = {
    "light": "light", "leve": "light", "simples": "light", "trivial": "light",
    "standard": "standard", "padrao": "standard", "padrão": "standard", "normal": "standard",
    "media": "standard", "média": "standard",
    "complex": "complex", "complexa": "complex", "complexo": "complex",
    "critica": "complex", "crítica": "complex", "alta": "complex",
}
HIGH_RISK_SIGNALS = ("contract", "migration", "sql_write", "concurrency", "performance", "auth", "legacy_no_tests")
SIGNAL_ALIASES = {
    "contract": "contract", "contrato": "contract", "contracts": "contract", "contratos": "contract",
    "migration": "migration", "migracao": "migration", "migração": "migration", "migrations": "migration",
    "sql_write": "sql_write", "sql-write": "sql_write", "sql": "sql_write", "ddl": "sql_write", "dml": "sql_write",
    "database": "sql_write", "banco": "sql_write",
    "concurrency": "concurrency", "concorrencia": "concurrency", "concorrência": "concurrency",
    "thread": "concurrency", "async": "concurrency", "lock": "concurrency",
    "performance": "performance", "desempenho": "performance",
    "auth": "auth", "authentication": "auth", "authorization": "auth", "security": "auth",
    "autenticacao": "auth", "autenticação": "auth", "seguranca": "auth", "segurança": "auth",
    "legacy_no_tests": "legacy_no_tests", "legacy-no-tests": "legacy_no_tests",
    "legacy": "legacy_no_tests", "legado": "legacy_no_tests",
}
DEFAULT_ROUTING_MATRIX: dict[str, dict] = {
    "planner": {"light": {"tier": "mid", "effort": "high"}, "standard": {"tier": "mid", "effort": "high"},
                "complex": {"tier": "top", "effort": "high"}, "floor": {"tier": "mid", "effort": "high"}},
    "coder": {"light": {"tier": "mid", "effort": "medium"}, "standard": {"tier": "mid", "effort": "high"},
              "complex": {"tier": "top", "effort": "medium"}},
    "reviewer": {"light": {"tier": "mid", "effort": "high"}, "standard": {"tier": "mid", "effort": "high"},
                 "complex": {"tier": "top", "effort": "high"}, "floor": {"tier": "mid", "effort": "high"}},
    "reviewer_fix": {"light": {"tier": "mid", "effort": "low"}, "standard": {"tier": "mid", "effort": "medium"},
                     "complex": {"tier": "mid", "effort": "medium"}},
    "explorer": {"light": {"tier": "fast", "effort": "medium"}, "standard": {"tier": "fast", "effort": "medium"},
                 "complex": {"tier": "mid", "effort": "high"}},
    "researcher": {"light": {"tier": "fast", "effort": "medium"}, "standard": {"tier": "mid", "effort": "medium"},
                   "complex": {"tier": "top", "effort": "high"}},
    "qa": {"light": {"tier": "mid", "effort": "medium"}, "standard": {"tier": "mid", "effort": "medium"},
           "complex": {"tier": "mid", "effort": "high"}},
    "documenter": {"light": {"tier": "fast", "effort": "medium"}, "standard": {"tier": "fast", "effort": "medium"},
                   "complex": {"tier": "fast", "effort": "medium"}},
}
# Provider preference order per local execution profile:
# - work: primary Claude; secondary Gemini (for review, docs and researcher); Codex only if both Claude and Gemini fail.
# - personal: Codex primary, Gemini secondary (for review, docs and researcher); never selects Claude.
PROFILE_PREFERENCES: dict[str, dict[str, list[str]]] = {
    "native": {r: ["chat"] for r in DELEGATED_ROLES},
    "work": {
        "planner": ["claude", "gemini", "codex", "chat"],
        "coder": ["claude", "gemini", "codex", "chat"],
        "reviewer": ["gemini", "claude", "codex", "chat"],
        "explorer": ["claude", "gemini", "codex", "chat"],
        "researcher": ["gemini", "claude", "codex", "chat"],
        "qa": ["claude", "gemini", "codex", "chat"],
        "documenter": ["gemini", "claude", "codex", "chat"],
    },
    "personal": {
        "planner": ["codex", "gemini"],
        "coder": ["codex", "gemini"],
        "reviewer": ["gemini", "codex"],
        "explorer": ["codex", "gemini"],
        "researcher": ["gemini", "codex"],
        "qa": ["codex", "gemini"],
        "documenter": ["gemini", "codex"],
    },
    "custom": {r: ["chat"] for r in DELEGATED_ROLES},
}
T3_PROVIDER_MAP = {"claudeagent": "claude", "claude": "claude", "codex": "codex",
                   "antigravity": "gemini", "gemini": "gemini"}
ROUTES_FILE_NAME = "routes.json"
ORCHESTRATOR = "orchestrator"
PLANNER = "planner"
EXPLORER = "explorer"
PROVIDERS = ("claude", "codex")
PROVIDER_LABEL = {"claude": "Claude (Claude Code)", "codex": "Codex (Codex CLI)", "gemini": "Gemini"}
EFFORT_ORDER = {"low": 0, "medium": 1, "high": 2, "xhigh": 3, "max": 4}
# native   = the provider's native subagents (Claude: Agent tool; Codex: spawn_agent)
# headless = one CLI process per task, via `aidw.py delegate`
DELEGATION_MODES = ("native", "headless")

ACTIONS = {"EXPLORE", "PLAN", "PLAN_APPROVAL", "PLAN_FIX", "IMPLEMENT", "TEST_PLAN", "REVIEW", "TRIAGE", "CODER_FIX",
           "USER_REVIEW", "TEST", "TEST_ADJUST", "MANUAL_TEST", "PR", "ESTIMATE", "FINAL_REVIEW", "DONE",
           "HUMAN_APPROVAL", "RETURN", "CODE_REVIEW", "QA_TEST",
           "ANSWER"}  # the lean modes (ask, investigate, card, kb-review, refine, explain): the answer is with the user
# Steps outside AiDW (the team reviews the PR, QA tests): recorded when the user says so; the panel shows them apart.
# The context may declare others ([[workflows.external_steps]]), each one before one of these.
EXTERNAL_STEPS = ("CODE_REVIEW", "QA_TEST")
# Before which steps a context's outside step may come: the outside ones and the PR (e.g. UX validation, after
# the tests and before opening the PR — flow v3).
EXTERNAL_BEFORE = (*EXTERNAL_STEPS, "PR")
EXTERNAL_STEP_RE = re.compile(r"^[A-Z][A-Z0-9_]*[A-Z0-9]$")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
DEFAULT_MCP = ["playwright", "chrome-devtools", "figma", "context7"]

DEFAULT_NAMES = {
    "orchestrator": "orchestrator",
    "planner": "planner",
    "explorer": "explorer",
    "researcher": "researcher",
    "coder": "coder",
    "reviewer": "reviewer",
    "qa": "qa",
    "documenter": "documenter",
}

# Demand artifact file-name prefixes (longest first: `plan-review-` and `test-plan-` before `plan-`).
ARTIFACT_PREFIXES = ("plan-review-", "test-plan-", "test-script-", "test-env-", "summary-", "plan-", "exploration-",
                     "research-", "task-", "triage-", "learnings-", "survey-", "coverage-", "security-", "points-")


def artifact_kind(file_name: str) -> str | None:
    """The prefix of a demand artifact file name (`summary-x.md` → `summary-`), or None."""
    return next((p for p in ARTIFACT_PREFIXES if file_name.startswith(p)), None)


# ---------------------------------------------------------------------------
# Old names (Portuguese, before flow v3) → current ones. Read ONLY by `aidw.py migrate`, the one-shot migration
# (F1, 2026-12): nothing else accepts an old name any more. Each table: old → new.
# ---------------------------------------------------------------------------
MIGRATE_ARTIFACTS = (  # demand artifact file-name prefixes (longest first: `plano-testes-` before `plano-`)
    ("revisao-plano-", "plan-review-"), ("plano-testes-", "test-plan-"), ("roteiro-testes-", "test-script-"),
    ("ambiente-teste-", "test-env-"), ("resumo-", "summary-"), ("triagem-plano-", "triage-plan-"),
    ("triage-plano-", "triage-plan-"), ("plano-", "plan-"), ("exploracao-", "exploration-"), ("tarefa-", "task-"),
    ("triagem-", "triage-"), ("aprendizados-", "learnings-"), ("levantamento-", "survey-"),
    ("cobertura-", "coverage-"), ("auditoria-seguranca-", "security-"), ("seguranca-", "security-"),
    ("pontos-", "points-"), ("bug-hunt-", "bugs-"), ("teste-orquestrador-", "qa-"), ("orchestrator-test-", "qa-"),
    ("resultado-e2e", "e2e-result"),
)
MIGRATE_FILES = {"estado.md": "state.md", "metricas.md": "metrics.md",
                 "metricas-orquestrador.md": "orchestrator-metrics.md"}
MIGRATE_DIRS = {"prints-ux": "ux-screenshots"}
MIGRATE_WORKFLOWS = {"desenvolvimento": "development", "levantamento": "survey"}
MIGRATE_SKILLS = {"preparar-worktree": "prepare-worktree", "verificar-premissa": "verify-premise"}
# Steps of the old flow → the step of flow v3 in the same phase.
MIGRATE_STEPS = {"SPEC": "PLAN", "PLAN_REVIEW": "PLAN", "TICKETS": "PLAN_APPROVAL", "PREPARE_REVIEW": "REVIEW",
                 "ORCHESTRATOR_TEST": "TEST", "DOCS": "PR"}
# Roles removed in flow v3 (the explorer and qa absorbed api; the reviewer, the bugs and security ones), and roles
# added after the first configs (a config without them gets them with the default).
MIGRATE_REMOVED_ROLES = ("api-db", "bug-hunter", "security")
MIGRATE_LATE_ROLES = (PLANNER, EXPLORER)
METRICS_LEVEL_RE = re.compile(r"^\|\s*(?:Date|Data)\s*\|[^|\n]*\|\s*(?:Level|N[ií]vel)\s*\|", re.M | re.I)


def is_generated(text: str) -> bool:
    return any(m in text for m in GENERATED_MARKS)

# Model and effort of each role (flow v3, no levels; decision, 2026-10-23): Opus for the orchestrator; Sonnet high
# for the planner, coder and reviewer; Sonnet medium for qa; Haiku for the explorer and the documenter. The allowed
# exceptions (go down on a re-review, go up when the result made no sense) live in [effort.variants] of
# routing.toml. On Codex the tier picks the equivalent (config/models.toml).
# skills  = available to the agent (listed in the prompt; it calls them with the Skill tool when needed)
# preload = subset injected whole at the start of every run — only what it always uses.
DEFAULT_AGENTS: dict[str, dict] = {
    "orchestrator": {"enabled": True, "tier": "top", "effort": "medium",
                     "skills": ["to-spec", "verify-premise", "prepare-worktree"]},
    # Planner: the plan, its fix and the tickets, in a fresh context (the orchestrator's stays lean).
    "planner": {"enabled": True, "tier": "mid", "effort": "high",
                "skills": ["to-spec", "verify-premise"], "preload": ["to-spec"]},
    # Explorer: cheap code reading, with `file:line`, and the queries (ids, contracts, SELECT through the
    # context's validator) that belonged to api, in a report the plan and the code reuse.
    "explorer": {"enabled": True, "tier": "fast", "effort": "low", "skills": ["database-safe"]},
    # Researcher: optional auxiliary to explorer when code/KB lack high confidence (docs, web, GitHub, videos).
    "researcher": {"enabled": True, "tier": "mid", "effort": "medium", "skills": []},
    "coder": {"enabled": True, "tier": "mid", "effort": "high", "skills": ["prepare-worktree"]},
    # Reviewer: quality, bugs and security in a single pass (the code-review skill covers all three).
    "reviewer": {"enabled": True, "tier": "mid", "effort": "high",
                 "skills": ["code-review", "verify-premise"], "preload": ["code-review"]},
    # QA: test script and test data in parallel with the coder; after the user's review, the test (API and browser
    # on its own, the rest assisted by the user).
    "qa": {"enabled": True, "tier": "mid", "effort": "medium", "skills": ["database-safe"]},
    # Documenter: the Tasks on the board and the PR text.
    "documenter": {"enabled": True, "tier": "fast", "effort": "medium", "skills": []},
}
SLUG_RE = re.compile(r"^[a-z][a-z0-9-]*$")
RESERVED_NAMES = {"general-purpose", "explore", "plan", "statusline-setup", "claude-code-guide",
                  "default", "worker"}
PLACEHOLDER_RE = re.compile(r"\{\{agent:([\w-]+)\}\}")

# Headless run of each role.
#   claude_mode: --permission-mode. `auto` runs the routine and denies what would fall into `ask` (commit,
#                push, sqlcmd…), which comes back in permission_denials. api stays on `default`: only
#                what is in allow (SQL validator, read-only git).
#   write:       where the Codex agent may write besides the AiDW root (which includes the state dir).
#   network:     network access of the Codex agent's commands (build with restore, APIs).
RUN_PROFILE = {
    "planner": {"claude_mode": "auto", "max_turns": 50, "write": "state", "network": False},
    "explorer": {"claude_mode": "auto", "max_turns": 40, "write": "state", "network": True},
    "researcher": {"claude_mode": "auto", "max_turns": 40, "write": "state", "network": True},
    "coder": {"claude_mode": "auto", "max_turns": 80, "write": "projects", "network": True},
    "reviewer": {"claude_mode": "auto", "max_turns": 40, "write": "state", "network": False},
    "documenter": {"claude_mode": "auto", "max_turns": 40, "write": "projects", "network": False},
    "qa": {"claude_mode": "auto", "max_turns": 40, "write": "state", "network": True},
}

DEFAULT_DENY = [
    "Bash(git push --force *)",
    "Bash(git push -f *)",
    "Bash(git reset --hard *)",
    "Bash(git clean -f *)",
    "PowerShell(git push --force *)",
    "PowerShell(git push -f *)",
    "PowerShell(git reset --hard *)",
    "PowerShell(git clean -f *)",
    "Read(**/.env)",
    "Read(**/.env.*)",
]


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

class Report:
    def __init__(self, quiet: bool = False) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.quiet = quiet

    def _print(self, tag: str, msg: str) -> None:
        if not self.quiet:
            print(f"  {tag} {msg}")

    def ok(self, msg: str) -> None:
        self._print("[ok]   ", msg)

    def info(self, msg: str) -> None:
        self._print("[--]   ", msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)
        self._print("[warn] ", msg)

    def error(self, msg: str) -> None:
        self.errors.append(msg)
        self._print("[error]", msg)


def heading(title: str) -> None:
    print(f"\n== {title} ==")


def rel(p: Path) -> str:
    """Path relative to the root, without following links (skill junctions show the link itself)."""
    try:
        return Path(os.path.abspath(p)).relative_to(ROOT).as_posix()
    except ValueError:
        return p.as_posix()


def win(p: Path | str) -> str:
    """Path in the system's format (backslashes on Windows)."""
    return str(Path(p))


# ---------------------------------------------------------------------------
# Config, catalog and context
# ---------------------------------------------------------------------------

def load_toml(path: Path) -> dict:
    with path.open("rb") as f:
        return tomllib.load(f)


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


MODEL_VERSION_TOKEN_RE = re.compile(r"^\d+(?:\.\d+)*$")
MODEL_VENDOR_PREFIXES = frozenset({"claude", "gpt", "gemini", "openai", "anthropic", "google"})
FOREIGN_GEMINI_PREFIXES = ("claude-", "gpt-", "o1-", "o3-", "o4-")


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
            if not effs and isinstance(m, dict):
                for opt in m.get("options") or []:
                    if isinstance(opt, dict) and opt.get("id") in ("effort", "reasoningEffort", "thought_level"):
                        opt_name = opt_name or str(opt.get("id"))
                        effs = opt.get("values") or []
                        break
            effs = effs or list(EFFORTS)
            models.append({"slug": str(slug), "efforts": [e for e in effs if e in EFFORTS]})
        avail = bool(item.get("canRunChildTask",
                              item.get("available", default_avail if default_avail is not None else bool(models))))
        out[key] = {"available": avail, "provider_instance_id": item.get("providerInstanceId") or key,
                    "models": models, "reason": item.get("reason") or "", "effort_option": opt_name}
    return out


def discover_provider_models(provider: str, catalog: dict, capabilities: dict | None = None,
                             chat_provider: str = "claude") -> dict:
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
                entries = raw.get("models", raw) if isinstance(raw, dict) else raw
                models = []
                for item in entries if isinstance(entries, list) else []:
                    slug = item if isinstance(item, str) else (item.get("id") or item.get("slug") or item.get("name"))
                    if slug:
                        effs = (item.get("efforts") if isinstance(item, dict) else None) or ["low", "medium", "high"]
                        models.append({"slug": str(slug), "efforts": [e for e in effs if e in EFFORTS]})
                if models:
                    return {"provider": "gemini", "available": True, "source": "gemini-cache",
                            "provider_instance_id": "antigravity", "reason": "", "models": models}
            except (OSError, json.JSONDecodeError):
                pass
        env_models = [s.strip() for s in (os.environ.get("AIDW_GEMINI_MODELS") or "").split(",") if s.strip()]
        if env_models:
            return {"provider": "gemini", "available": True, "source": "gemini-env",
                    "provider_instance_id": "antigravity", "reason": "",
                    "models": [{"slug": s, "efforts": ["low", "medium", "high"]} for s in env_models]}
        return {"provider": "gemini", "available": False, "source": "none", "provider_instance_id": "antigravity",
                "reason": "no authenticated Gemini catalog (save t3-capabilities.json, ~/.gemini/models_cache.json or pass --capabilities)",
                "models": []}
    return {"provider": provider, "available": False, "source": "none", "provider_instance_id": provider,
            "reason": f"no authenticated {provider} catalog (pass --capabilities)", "models": []}


def resolve_provider_models(provider: str, cfg: dict, catalog: dict, capabilities: dict | None = None,
                            chat_provider: str = "claude") -> dict:
    """Applies the provider's family ruler to its discovered catalog: resolves top/mid/fast to the newest version
    of each declared family, keeps chat_only families out of agents, and reports any unknown/new family."""
    ruler = load_provider_ruler(cfg)[provider]
    disc = discover_provider_models(provider, catalog, capabilities, chat_provider)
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
        resolved_tiers[tier] = {
            "family": fam,
            "model_id": m["slug"],
            "label": m.get("label") or (cat_match.get("label") if cat_match else f"{provider}-{fam}"),
            "name": m.get("name") or (cat_match.get("name") if cat_match else f"{provider.capitalize()} {fam.capitalize()}"),
            "efforts": m.get("efforts") or (list(cat_match.get("efforts", [])) if cat_match else list(EFFORTS)),
        }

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


def default_config(provider: str = "claude") -> dict:
    """Every default lives here (plan v4, C4): the user config only says what differs from it."""
    return {
        "provider": {"name": provider},
        "delegation": {"mode": "native"},
        "execution": {"profile": DEFAULT_EXECUTION_PROFILE, "providers": []},
        "routing": {},
        "models": {},
        "workspace": {"project_dirs": []},
        "worktree": {"root": DEFAULT_WORKTREE_ROOT},
        "mcp": {"enabled": list(DEFAULT_MCP)},
        "context": {"active": ""},
        "ui": {"language": DEFAULT_LANGUAGE},
        "policies": {"deny": list(DEFAULT_DENY), "ask": []},
        "agents": json.loads(json.dumps({role: {k: v for k, v in a.items() if k != "tier"}
                                         for role, a in DEFAULT_AGENTS.items()})),
    }


# The keys of the user config (aidw.config.toml). Everything else has its default in code: an older config that
# still sets it keeps working (the value is honored) and `doctor` says which lines can go.
USER_KEYS = ("ui.language", "workspace.project_dirs", "execution.profile", "execution.providers",
             "agents.<role>.name")
ADVANCED_SECTIONS = ("provider", "delegation", "worktree", "mcp", "policies")
AGENT_ADVANCED_KEYS = ("enabled", "model", "effort", "skills", "preload")


def load_config_state() -> dict:
    """This machine's mutable selections (state/config.json): today the active context. Never versioned."""
    try:
        data = json.loads(CONFIG_STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_config_state(cfg: dict) -> None:
    data = load_config_state()
    data["context"] = {"active": str(cfg.get("context", {}).get("active") or "")}
    write_json_atomic(CONFIG_STATE_FILE, data)


def state_active_context() -> str | None:
    """The active context recorded in state/config.json; None when it was never recorded there."""
    value = load_config_state().get("context", {})
    value = value.get("active") if isinstance(value, dict) else None
    return value if isinstance(value, str) else None


def load_raw_config() -> dict:
    return load_toml(CONFIG_FILE) if CONFIG_FILE.exists() else {}


def load_config() -> dict | None:
    if not CONFIG_FILE.exists():
        return None
    cfg = load_toml(CONFIG_FILE)
    base = default_config()
    for section in ("provider", "delegation", "execution", "routing", "models", "workspace", "worktree", "mcp",
                    "context", "ui", "policies"):
        base[section].update(cfg.get(section, {}))
    base["ui"]["language"] = str(base["ui"].get("language") or DEFAULT_LANGUAGE).strip() or DEFAULT_LANGUAGE
    base["execution"]["profile"] = str(base["execution"].get("profile") or "").strip() or DEFAULT_EXECUTION_PROFILE
    providers = base["execution"].get("providers") or []
    base["execution"]["providers"] = [str(p).strip() for p in providers] if isinstance(providers, list) else providers
    # Each [agents.<role>] goes on top of that role's default: a config with only one custom name keeps every other
    # agent (the whole map used to be replaced, so the roles it did not list disappeared).
    for role, a in cfg.get("agents", {}).items():
        defaults = {k: v for k, v in DEFAULT_AGENTS.get(role, {"enabled": True, "skills": []}).items()
                    if k != "tier"}
        base["agents"][role] = {**defaults, **a}
    # The active context lives in state/config.json. An old config's [context] active is read only while the state
    # has none: the first `context use`, setup, configure or apply records it there.
    active = state_active_context()
    if active is not None:
        base["context"]["active"] = active
    return base


def execution_providers(cfg: dict) -> list[str]:
    """[execution] providers, or the chat's provider when the list is empty."""
    return list(cfg.get("execution", {}).get("providers") or [cfg["provider"]["name"]])


def check_execution(cfg: dict, rep: Report) -> None:
    """Validates [execution], optional [routing] preferences (custom profile) and optional [models] ruler overrides."""
    ex = cfg.get("execution", {})
    profile = ex.get("profile")
    if profile not in EXECUTION_PROFILES:
        rep.error(f"aidw.config.toml: [execution] profile = {profile!r} is unknown "
                  f"(use one of: {', '.join(EXECUTION_PROFILES)})")
    providers = ex.get("providers")
    if not isinstance(providers, list):
        rep.error("aidw.config.toml: [execution] providers must be a list, e.g. [\"claude\"]")
    else:
        for p in providers:
            if p not in EXECUTION_PROVIDERS:
                rep.error(f"aidw.config.toml: [execution] providers has the unknown provider {p!r} "
                          f"(use: {', '.join(EXECUTION_PROVIDERS)})")
        if profile == "personal" and "claude" in providers:
            rep.warn("aidw.config.toml: profile 'personal' never selects Claude; 'claude' in [execution] providers "
                     "is ignored")
    valid_targets = (*EXECUTION_PROVIDERS, "chat")
    for role, prefs in (cfg.get("routing") or {}).items():
        if role not in DELEGATED_ROLES:
            rep.error(f"aidw.config.toml: [routing] unknown role {role!r} (use: {', '.join(DELEGATED_ROLES)})")
            continue
        if not isinstance(prefs, list) or not prefs:
            rep.error(f"aidw.config.toml: [routing] {role} must be a non-empty list of providers")
            continue
        for p in prefs:
            if p not in valid_targets:
                rep.error(f"aidw.config.toml: [routing] {role} has unknown provider {p!r} "
                          f"(use: {', '.join(valid_targets)})")
    for prov, over in (cfg.get("models") or {}).items():
        if prov not in EXECUTION_PROVIDERS:
            rep.error(f"aidw.config.toml: [models.{prov}] unknown provider (use: {', '.join(EXECUTION_PROVIDERS)})")
            continue
        if not isinstance(over, dict):
            rep.error(f"aidw.config.toml: [models.{prov}] must be a table (top/mid/fast/chat_only)")
            continue
        for key, val in over.items():
            if key in TIERS:
                if not isinstance(val, str) or not val.strip():
                    rep.error(f"aidw.config.toml: [models.{prov}] {key} must be a non-empty family name")
            elif key == "chat_only":
                if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
                    rep.error(f"aidw.config.toml: [models.{prov}] chat_only must be a list of family names")
            else:
                rep.error(f"aidw.config.toml: [models.{prov}] unknown key {key!r} (use: top, mid, fast, chat_only)")


def config_hints(catalog: dict) -> list[str]:
    """What an older aidw.config.toml still sets that is no longer the user's to set (plan v4, C4): the value is
    honored, and the hint says which lines can go."""
    raw = load_raw_config()
    if not raw:
        return []
    hints = []
    if "active" in raw.get("context", {}):
        where = "state/config.json" + (" (already recorded there)" if state_active_context() is not None else
                                      " (recorded at the next `context use`, apply or install)")
        hints.append(f"[context] active moved to {where}: remove the [context] section from aidw.config.toml")
    provider = raw.get("provider", {}).get("name", "claude")
    base = default_config(provider)
    base["provider"]["name"] = "claude"  # the default provider; the rest of `base` is the chosen provider's
    same = [f"[{section}] {key}" for section in ADVANCED_SECTIONS for key, value in raw.get(section, {}).items()
            if base[section].get(key) == value]
    cfg = {"provider": {"name": provider}}
    for role, a in raw.get("agents", {}).items():
        if role in DEFAULT_AGENTS:
            differs = agent_differences(cfg, role, a, catalog)
            same += [f"[agents.{role}] {k}" for k in AGENT_ADVANCED_KEYS if k in a and k not in differs]
    if same:
        hints.append("equal to the default (now in code), can be removed from aidw.config.toml: " + ", ".join(same))
    extra = [f"[{s}] {k}" for s in ADVANCED_SECTIONS for k, v in raw.get(s, {}).items()
             if f"[{s}] {k}" not in same]
    extra += [f"[agents.{r}] {k}" for r, a in raw.get("agents", {}).items() for k in AGENT_ADVANCED_KEYS
              if k in a and f"[agents.{r}] {k}" not in same]
    if extra:
        hints.append("advanced overrides kept (they differ from the default): " + ", ".join(extra))
    return hints


def ui_language(cfg: dict | None) -> str:
    """The language the orchestrator chat uses with the user ([ui] language; default English)."""
    return ((cfg or {}).get("ui", {}).get("language") or DEFAULT_LANGUAGE).strip() or DEFAULT_LANGUAGE


def context_language(cfg: dict | None, ctx: dict | None) -> str:
    """The language of the context's content and of the demand artifacts: context.toml `language`, inheriting
    the AiDW [ui] language."""
    return ((ctx or {}).get("language") or "").strip() or ui_language(cfg)


LANGUAGE_TAG_RE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
LANGUAGE_NAMES = {"en": "English", "pt-BR": "Portuguese (Brazil)", "pt": "Portuguese", "es": "Spanish"}


def language_label(tag: str) -> str:
    """`pt-BR` → `Portuguese (Brazil) (pt-BR)`; an unknown tag is shown as is."""
    name = LANGUAGE_NAMES.get(tag) or LANGUAGE_NAMES.get(tag.split("-")[0], "")
    return f"{name} (`{tag}`)" if name else f"`{tag}`"


def slugify(text: str) -> str:
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9]+", "-", s)).strip("-")


def agent_names(role: str, agent: dict) -> tuple[str, str]:
    """(slug, display name). The configured name may have accents and spaces; the slug is the
    identifier used in commands and files."""
    raw = (agent.get("name") or "").strip() or DEFAULT_NAMES.get(role, role)
    slug = slugify(raw)
    if raw != slug:
        return slug, raw
    words = [w.upper() if len(w) <= 3 else w.capitalize() for w in raw.split("-")]
    return slug, " ".join(words)


def toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        return "[" + ", ".join(toml_value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{k} = {toml_value(x)}" for k, x in v.items()) + " }"
    raise TypeError(f"type not supported in TOML: {type(v)}")


def render_config(cfg: dict) -> str:
    """The user config: the keys in USER_KEYS, and an advanced value only when it differs from the default (so a
    rewrite never loses a choice). The active context is not here: it lives in state/config.json."""
    ex = cfg.get("execution", {})
    out = [
        f"# AiDW configuration. {GENERATED_MARK} configure on {date.today().isoformat()}.",
        "# Local to this machine (not versioned). Every other setting has its default in code.",
        "# You may edit it by hand; then run `python aidw.py install` and open a new chat.",
        "# Warning: `configure` rewrites this file (your own comments are lost).",
        "",
        "[ui]",
        '# The language the orchestrator chat talks to you in (BCP-47 tag: "en", "pt-BR", ...). A context\'s own',
        "# content and the demand artifacts use the context's `language` (context.toml), which inherits this one.",
        f"language = {toml_value(ui_language(cfg))}",
        "",
        "[workspace]",
        "# Your projects' folders. Open to the orchestrator and every agent.",
        f"project_dirs = {toml_value(cfg['workspace']['project_dirs'])}",
        "",
        "[execution]",
        "# profile: native | work | personal | custom (docs/configuration.md). Used by `aidw.py route`.",
        "# providers: the ones this machine may use (claude, codex, gemini; [] = the chat's).",
        f"profile = {toml_value(ex.get('profile') or DEFAULT_EXECUTION_PROFILE)}",
        f"providers = {toml_value(list(ex.get('providers') or []))}",
    ]
    advanced = advanced_config_lines(cfg)
    agents = agent_config_lines(cfg)
    if agents:
        out += ["", "# [agents.<role>] name: the agent's name (accents and spaces allowed). Other keys there are",
                "# advanced: they differ from the role's default.", *agents]
    if advanced:
        out += ["", "# Advanced: values that differ from the default in code.", *advanced]
    return "\n".join(out) + "\n"


def agent_differences(cfg: dict, role: str, a: dict, catalog: dict | None = None) -> dict:
    """The advanced keys of [agents.<role>] that differ from the role's default (a model equal to the role's tier
    model is the default)."""
    if role not in DEFAULT_AGENTS:
        return {k: a[k] for k in AGENT_ADVANCED_KEYS if k in a}
    default = DEFAULT_AGENTS[role]
    diff = {}
    for k in AGENT_ADVANCED_KEYS:
        if k not in a:
            continue
        if k == "model":
            catalog = catalog if catalog is not None else load_catalog()
            same = a[k] == tier_model(catalog, cfg["provider"]["name"], default.get("tier", "mid"))
        elif k == "enabled":
            same = a[k] is True
        else:
            same = a[k] == default.get(k, [] if k in ("skills", "preload") else None)
        if not same:
            diff[k] = a[k]
    return diff


def agent_config_lines(cfg: dict) -> list[str]:
    """[agents.<role>] sections: the custom name and what differs from the role's default; nothing for the rest."""
    out: list[str] = []
    for role, a in cfg["agents"].items():
        lines = ([f"name = {toml_value(a['name'])}"] if a.get("name") else []) + \
                [f"{k} = {toml_value(v)}" for k, v in agent_differences(cfg, role, a).items()]
        if lines:
            out += ["", f"[agents.{role}]", *lines]
    return out


def advanced_config_lines(cfg: dict) -> list[str]:
    """The sections that differ from the defaults (provider, delegation, worktree, mcp, policies) as TOML lines;
    [] for a default config."""
    base = default_config(cfg["provider"]["name"])
    out: list[str] = []
    if cfg["provider"]["name"] != "claude":
        out += ["", "[provider]", f"name = {toml_value(cfg['provider']['name'])}"]
    for section in ("delegation", "worktree", "mcp", "policies"):
        diff = {k: v for k, v in cfg.get(section, {}).items() if base[section].get(k) != v}
        if diff:
            out += ["", f"[{section}]", *[f"{k} = {toml_value(v)}" for k, v in diff.items()]]
    if cfg.get("routing"):
        out += ["", "[routing]", *[f"{k} = {toml_value(v)}" for k, v in cfg["routing"].items()]]
    for prov, over in (cfg.get("models") or {}).items():
        if isinstance(over, dict) and over:
            out += ["", f"[models.{prov}]", *[f"{k} = {toml_value(v)}" for k, v in over.items()]]
    return out


def list_contexts() -> list[str]:
    if not CONTEXTS_DIR.is_dir():
        return []
    return sorted(d.name for d in CONTEXTS_DIR.iterdir() if (d / "context.toml").exists())


def expand_vars(value, variables: dict[str, str]):
    """{{root}} and {{context}} in context.toml strings (paths in the system's format)."""
    if isinstance(value, str):
        for k, v in variables.items():
            value = value.replace("{{" + k + "}}", v)
        return value
    if isinstance(value, list):
        return [expand_vars(x, variables) for x in value]
    if isinstance(value, dict):
        return {k: expand_vars(x, variables) for k, x in value.items()}
    return value


def path_vars(ctx_dir: Path | None) -> dict[str, str]:
    variables = {"root": win(ROOT)}
    if ctx_dir:
        variables["context"] = win(ctx_dir)
    return variables


def load_context(cfg: dict, rep: Report) -> dict | None:
    name = cfg["context"]["active"]
    if not name:
        return None
    path = CONTEXTS_DIR / name / "context.toml"
    if not path.exists():
        rep.error(f"context {name!r} not found ({rel(path)}): clone its repository into "
                  f"contexts/{name}/ or run `setup` to choose another, create one or go on without one")
        return None
    ctx = expand_vars(load_toml(path), path_vars(path.parent))
    ctx["name"] = name
    ctx["dir"] = path.parent
    ctx.setdefault("description", name)
    for agent, spec in ctx.get("agents", {}).items():
        for inc in spec.get("include", []):
            if not (ctx["dir"] / inc).is_file():
                rep.error(f"context {name}: [agents.{agent}] includes a missing file {inc!r}")
        for ref in spec.get("reference", []):
            if not (ctx["dir"] / ref.get("path", "")).is_file():
                rep.error(f"context {name}: [agents.{agent}] missing reference {ref.get('path')!r}")
    systems = ctx.get("systems", {})
    for key, sysdef in systems.items():
        for dep in sysdef.get("depends_on", []):
            if dep not in systems:
                rep.warn(f"context {name}: system {key!r} depends on {dep!r}, which is not in [systems]")
        for repo in sysdef.get("repos", []):
            if not Path(repo).is_dir():
                rep.warn(f"context {name}: repository of system {key!r} does not exist: {repo}")
    check_environments(ctx, rep)
    check_privacy_config(ctx, rep)
    return ctx


def check_privacy_config(ctx: dict, rep: Report) -> None:
    """Validates optional [privacy] section in context.toml (terms and ignore lists)."""
    if "privacy" not in ctx:
        return
    priv = ctx["privacy"]
    if not isinstance(priv, dict):
        rep.error(f"context {ctx['name']}: [privacy] must be a table (terms = [...], ignore = [...])")
        return
    for key in ("terms", "ignore"):
        if key not in priv:
            continue
        val = priv[key]
        if not isinstance(val, list) or any(not isinstance(item, str) or not item.strip() for item in val):
            rep.error(f"context {ctx['name']}: [privacy] {key} must be a list of non-empty strings")


def check_environments(ctx: dict, rep: Report) -> None:
    """[environments]: test, test_fallback and every explore entry must be one of `order`."""
    envs = ctx.get("environments", {})
    order = envs.get("order", [])
    for field in ("test", "test_fallback"):
        if envs.get(field) and envs[field] not in order:
            rep.error(f"context {ctx['name']}: [environments] {field} = {envs[field]!r} is not in order {order}")
    for env in envs.get("explore", []):
        if env not in order:
            rep.error(f"context {ctx['name']}: [environments] explore names {env!r}, which is not in order {order}")


def environment_lines(ctx: dict | None) -> list[str]:
    """The context's environments ([environments]) as Runtime lines: the order towards production, where tests run,
    the fallback and where the explorer reads. Nothing when the context declares none."""
    envs = ctx.get("environments", {}) if ctx else {}
    order = envs.get("order", [])
    if not order:
        return []
    code = lambda names: ", ".join(f"`{n}`" for n in names)
    lines = [f"- Environments, from the furthest to the closest to production: {' → '.join(f'`{n}`' for n in order)}"]
    if envs.get("test"):
        fallback = (f"; `{envs['test_fallback']}` only for a step that cannot be proved there — proposed with the "
                    f"reason, for that case only, never as the new default" if envs.get("test_fallback") else "")
        lines.append(f"- Test environment: `{envs['test']}` by default{fallback}")
    if envs.get("explore"):
        lines.append(f"- Explore in: {code(envs['explore'])} — every one of them; when they disagree, trust the one "
                     f"with more data and, in a tie, the one closest to production")
    return lines


def context_missing(cfg: dict) -> bool:
    name = cfg["context"]["active"]
    return bool(name) and not (CONTEXTS_DIR / name / "context.toml").exists()


def state_dir(ctx: dict | None) -> Path:
    return ROOT / (ctx.get("state_dir", "state") if ctx else "state")


def session_dirs(ctx: dict | None) -> list[Path]:
    """Folders the orchestrator session takes along: the active context's (plans, references) and the demands'
    state when it lives outside it."""
    dirs = [ctx["dir"]] if ctx else []
    state = state_dir(ctx)
    if not any(state == d or d in state.parents for d in dirs):
        dirs.append(state)
    return dirs


def worktree_root(cfg: dict) -> Path:
    return Path(os.path.expanduser(cfg["worktree"]["root"]))


def required_folders(cfg: dict, ctx: dict | None) -> list[tuple[Path, str]]:
    """Folders AiDW needs and that setup creates when missing."""
    return [(CONTEXTS_DIR, "work contexts"), (state_dir(ctx), "demand state"),
            (worktree_root(cfg), "demand worktrees")]


def code_dirs(cfg: dict, ctx: dict | None) -> list[str]:
    """Where the agents touch code: the project folders and the root of the demands' worktrees."""
    return list(dict.fromkeys([*project_dirs(cfg, ctx), worktree_root(cfg).as_posix()]))


def project_dirs(cfg: dict, ctx: dict | None) -> list[str]:
    """Allowed folders: the workspace's (machine) + the context's, without repetition."""
    dirs = [*cfg["workspace"]["project_dirs"], *(ctx.get("additional_dirs", []) if ctx else [])]
    return list(dict.fromkeys(d.replace("\\", "/").rstrip("/") for d in dirs))


def available_skills(ctx: dict | None, rep: Report) -> dict[str, Path]:
    skills = {d.name: d for d in sorted(SKILLS_DIR.iterdir()) if (d / "SKILL.md").exists()}
    ctx_skills = ctx["dir"] / "skills" if ctx else None
    if ctx_skills and ctx_skills.is_dir():
        for d in sorted(ctx_skills.iterdir()):
            if (d / "SKILL.md").exists():
                if d.name in skills:
                    rep.warn(f"context skill {d.name!r} replaces the generic skill")
                skills[d.name] = d
    return skills


def context_files(ctx: dict | None, role: str) -> list[Path]:
    if not ctx:
        return []
    return [ctx["dir"] / inc for inc in ctx.get("agents", {}).get(role, {}).get("include", [])]


def orchestrator_policy_refs(ctx: dict | None) -> list[tuple[Path, str]]:
    """Policies the orchestrator reads on demand (frontmatter `orchestrator_when`)."""
    return [(f, w) for f in policy_files(ctx) if (w := read_frontmatter(f)[0].get("orchestrator_when"))]


def policy_files(ctx: dict | None, role: str | None = None) -> list[Path]:
    """The policies; with `role`, only those whose frontmatter `roles` names it (no `roles` = every role)."""
    files = sorted(POLICIES_DIR.glob("*.md"))
    if ctx and (ctx["dir"] / "policies").is_dir():
        files += sorted((ctx["dir"] / "policies").glob("*.md"))
    if role is None:
        return files
    return [f for f in files if role in policy_roles(f, role)]


def policy_roles(path: Path, default: str) -> list[str]:
    roles = read_frontmatter(path)[0].get("roles")
    if not roles:
        return [default]
    return csv_field(roles.strip("[]")) if isinstance(roles, str) else list(roles)


# How much of the context's *Systems* each role gets, unless the context says otherwise
# (`[agents.<role>] systems = "full" | "short" | "none"`): who explores, plans or builds needs the build and test
# commands and the notes; the others only locate the system and its knowledge note.
SYSTEMS_BY_ROLE = {"explorer": "full", "planner": "full", "coder": "full"}


def systems_mode(ctx: dict | None, role: str) -> str:
    mode = (ctx or {}).get("agents", {}).get(role, {}).get("systems") or SYSTEMS_BY_ROLE.get(role, "short")
    return mode if mode in ("full", "short", "none") else "full"


def resolve(cfg: dict, catalog: dict, ctx: dict | None, skills: dict, rep: Report) -> dict[str, dict]:
    """Validates the config and returns {role: {name, display, model, effort, skills, enabled…}}."""
    provider = cfg["provider"]["name"]
    if provider not in PROVIDERS:
        rep.error(f"provider.name must be {' or '.join(PROVIDERS)} (current: {provider!r})")
        return {}
    for key, m in catalog.items():
        if m.get("provider") not in PROVIDERS:
            rep.error(f"config/models.toml: {key} with invalid provider {m.get('provider')!r}")
        for e in m.get("efforts", []):
            if e not in EFFORTS:
                rep.error(f"config/models.toml: invalid effort in {key}: {e!r}")

    if cfg["delegation"]["mode"] not in DELEGATION_MODES:
        rep.error(f"delegation.mode must be {' or '.join(DELEGATION_MODES)} "
                  f"(current: {cfg['delegation']['mode']!r})")
    agents = cfg["agents"]
    if ORCHESTRATOR not in agents or not agents[ORCHESTRATOR].get("enabled", True):
        rep.error("the orchestrator agent is required and must be enabled")

    resolved = {}
    for role, a in agents.items():
        key = a.get("model")
        if key and key not in catalog:
            rep.error(f"agent {role}: model {key!r} does not exist in config/models.toml")
            continue
        if key and catalog[key]["provider"] != provider:
            key = equivalent_model(catalog, key, provider,  # e.g. `opus` on Codex → Codex's top
                                   DEFAULT_AGENTS.get(role, {}).get("tier", "mid"))
        if not key:
            key = tier_model(catalog, provider, DEFAULT_AGENTS.get(role, {}).get("tier", "mid"))
        if not key:
            rep.error(f"agent {role}: no model of provider {provider} in config/models.toml")
            continue
        model = {**catalog[key], "key": key}
        effort = a.get("effort") or ""
        if effort and effort not in EFFORTS:
            rep.error(f"agent {role}: invalid effort {effort!r} (valid: {', '.join(EFFORTS)})")
        if not model.get("efforts"):
            effort = ""
        elif effort and effort not in model["efforts"]:
            rep.error(f"agent {role}: {model['name']} does not accept effort {effort!r}")
        if a.get("enabled", True) and role != ORCHESTRATOR and not (AGENTS_DIR / role / "AGENT.md").exists():
            rep.error(f"agent {role}: agents/{role}/AGENT.md does not exist"
                      + (" (a role removed in flow v3: run `python aidw.py migrate`)"
                         if role in MIGRATE_REMOVED_ROLES else ""))
        ctx_agent = ctx.get("agents", {}).get(role, {}) if ctx else {}
        all_skills = list(dict.fromkeys([*a.get("skills", []), *ctx_agent.get("skills", [])]))
        preload = list(dict.fromkeys([*a.get("preload", []), *ctx_agent.get("preload", [])]))
        for s in all_skills:
            if s not in skills:
                rep.error(f"agent {role}: skill {s!r} not found"
                          + (" (an old name: run `python aidw.py migrate`)" if s in MIGRATE_SKILLS else ""))
        for s in preload:
            if s not in all_skills:
                rep.error(f"agent {role}: preload {s!r} must also be in skills")
        slug, display = agent_names(role, a)
        resolved[role] = {"role": role, "enabled": a.get("enabled", True), "name": slug,
                          "display": display, "skills": all_skills, "preload": preload, "model": model,
                          "effort": effort}

    seen: dict[str, str] = {}
    for role, a in resolved.items():
        if not SLUG_RE.match(a["name"]):
            rep.error(f"agent {role}: invalid name {a['name']!r} (must start with a letter)")
        elif a["name"] in RESERVED_NAMES:
            rep.error(f"agent {role}: name {a['name']!r} is reserved by the CLI")
        elif a["name"] in seen:
            rep.error(f"agents {seen[a['name']]} and {role} have the same name {a['name']!r}")
        seen.setdefault(a["name"], role)
    return resolved


def deep_merge(base: dict, over: dict) -> dict:
    """`over` on top of `base`: tables merge, the rest (values and lists) replaces."""
    out = dict(base)
    for key, value in over.items():
        out[key] = deep_merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


def context_routing_file(ctx: dict | None) -> Path | None:
    path = ctx["dir"] / "routing.toml" if ctx else None
    return path if path and path.is_file() else None


RULE_LINE_RE = re.compile(r'^\s*([\w-]+)\s*=\s*"([^"]*)"\s*(?:#\s*(.*?))?\s*$')


def rule_comments(path: Path) -> dict[str, str]:
    """The trailing `# comment` of each line of `[rules]` (tomllib drops comments): the short reason the
    orchestrator sees next to each rule."""
    notes, inside = {}, False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith("["):
            inside = line.strip() == "[rules]"
        elif inside and (m := RULE_LINE_RE.match(line)):
            notes[m.group(1)] = m.group(3) or ""
    return notes


def routing_rules_table(routing: dict, ctx: dict | None) -> str:
    """The merged `[rules]` (core + the active context's) as one table line per rule, so the orchestrator applies
    them without opening a file (a relative path does not resolve from a chat opened elsewhere). A rule the context
    redefines takes the context's comment."""
    notes = rule_comments(ROUTING_FILE) if ROUTING_FILE.exists() else {}
    if over := context_routing_file(ctx):
        notes.update(rule_comments(over))
    rules = routing.get("rules", {})
    if not rules:
        return ""
    rows = ["## Routing rules", "", "`state` the agent returned → the next action"
            + (" (the core rules with the active context's on top)." if over else "."), "",
            "| state | Action | When |", "|---|---|---|"]
    cell = {st: notes.get(st, "").replace("|", "\\|") for st in rules}
    rows += [f"| `{st}` | `{action}` | {cell[st]} |" for st, action in rules.items()]
    return "\n".join(rows)


def routing_matrix(routing: dict) -> dict[str, dict]:
    """Per-delegation tier/effort matrix: core defaults with [routing.matrix] (and any context override) on top."""
    return deep_merge(DEFAULT_ROUTING_MATRIX, (routing or {}).get("routing", {}).get("matrix", {}))


def load_routing(rep: Report, ctx: dict | None = None) -> dict:
    """The core routing.toml with the active context's on top (only what it redefines: rules and routing.matrix)."""
    routing = load_toml(ROUTING_FILE) if ROUTING_FILE.exists() else {}
    if over := context_routing_file(ctx):
        routing = deep_merge(routing, load_toml(over))
    for st, action in routing.get("rules", {}).items():
        if action not in ACTIONS:
            rep.error(f"routing.toml: unknown action {action!r} in {st!r} "
                      f"(valid: {', '.join(sorted(ACTIONS))})")
    valid_matrix_keys = (*DELEGATED_ROLES, "reviewer_fix")
    for role, row in routing.get("routing", {}).get("matrix", {}).items():
        if role not in valid_matrix_keys:
            rep.error(f"routing.toml: [routing.matrix] names an unknown role {role!r}")
            continue
        if not isinstance(row, dict):
            rep.error(f"routing.toml: [routing.matrix.{role}] must be a table")
            continue
        for lvl, spec in row.items():
            if lvl not in (*COMPLEXITY_LEVELS, "floor"):
                rep.error(f"routing.toml: [routing.matrix.{role}] unknown key {lvl!r}")
                continue
            if not isinstance(spec, dict):
                rep.error(f"routing.toml: [routing.matrix.{role}.{lvl}] must be a table with tier and effort")
                continue
            if spec.get("tier") not in TIERS:
                rep.error(f"routing.toml: [routing.matrix.{role}.{lvl}] invalid tier {spec.get('tier')!r}")
            if spec.get("effort") not in EFFORTS:
                rep.error(f"routing.toml: [routing.matrix.{role}.{lvl}] invalid effort {spec.get('effort')!r}")
    eff = routing.get("effort", {})
    if "levels" in eff:
        rep.warn("routing.toml: [effort.levels] was removed in flow v3 and is ignored; use [routing.matrix]")
    for role, variants in eff.get("variants", {}).items():
        if role not in DEFAULT_AGENTS or role == ORCHESTRATOR:
            rep.error(f"routing.toml: [effort.variants] names an unknown role {role!r}")
            continue
        if not isinstance(variants, list):
            rep.error(f"routing.toml: [effort.variants.{role}] must be a list ([[effort.variants.{role}]])")
            continue
        for v in variants:
            if not v.get("when"):
                rep.error(f"routing.toml: variant of {role} without `when` (the reason that allows using it)")
            if v.get("effort") and v["effort"] not in EFFORTS:
                rep.error(f"routing.toml: variant of {role}: invalid effort {v['effort']!r}")
    return routing


def attach_variants(resolved: dict, routing: dict, catalog: dict, rep: Report) -> None:
    """Resolves, per role, the variants (`a["variants"]`: name → model, effort and when to use): the agent's default
    and the exceptions in [effort.variants.<role>] (another effort and, sometimes, another model). The default keeps
    the base name; another effort becomes `<name>-<effort>` and another model `<name>-<alias>-<effort>` (Claude pins
    model and effort in the subagent file)."""
    specs = routing.get("effort", {}).get("variants", {})
    for role, a in resolved.items():
        if role == ORCHESTRATOR:
            continue
        base = a["model"]
        base_effort = a["effort"] if base.get("efforts") else ""
        variants: dict[str, dict] = {a["name"]: {"model": base, "effort": base_effort, "when": ""}}
        for spec in specs.get(role, []) if isinstance(specs.get(role), list) else []:
            model = base
            if key := spec.get("model"):
                if key not in catalog:
                    rep.error(f"routing.toml: variant of {role}: model {key!r} does not exist in config/models.toml")
                    continue
                eq = equivalent_model(catalog, key, base["provider"])  # from another provider: the equivalent
                model = {**catalog[eq], "key": eq} if eq else base
            effort = (spec.get("effort") or base_effort) if model.get("efforts") else ""
            if effort and effort not in model["efforts"]:
                rep.error(f"routing.toml: variant of {role}: {model['name']} does not accept effort {effort!r}")
                continue
            if model["key"] == base["key"] and effort == base_effort:
                name = a["name"]
            elif model["key"] == base["key"]:
                name = f"{a['name']}-{effort}"
            else:
                name = "-".join(x for x in (a["name"], model.get("alias") or model["key"], effort) if x)
            variants.setdefault(name, {"model": model, "effort": effort, "when": spec.get("when", "")})
        a["variants"] = variants


def variant_name(a: dict, model: dict, effort: str) -> str:
    for name, v in a.get("variants", {}).items():
        if v["model"]["key"] == model["key"] and v["effort"] == effort:
            return name
    return a["name"]


def model_tag(m: dict) -> str:
    """How the model appears to the user: the family without version (`label`); `model_id` is what goes to the CLI."""
    return m.get("label") or m["model_id"]


def model_label(a: dict, effort: str | None = None) -> str:
    effort = a["effort"] if effort is None else effort
    e = f", effort {effort}" if effort and a["model"].get("efforts") else ""
    return f"{a['model']['name']} (`{model_tag(a['model'])}`{e})"


def header(a: dict, effort: str) -> str:
    e = f" {effort.capitalize()}" if effort and a["model"].get("efforts") else ""
    return f"## {a['display']} - {model_tag(a['model'])}{e}"


# ---------------------------------------------------------------------------
# Routing, complexity and model ruler (plan v4, sections B and C)
# ---------------------------------------------------------------------------

DELIVERY_HEAD_RE = re.compile(r"(?m)^###\s+(E\d+)\s*[—–:\-]\s*([^\n]+)$")
COMPLEXITY_LINE_RE = re.compile(r"(?mi)^-\s*(?:Complexity|Complexidade)\s*:\s*(.+)$")
LEGACY_COMPLEX_RE = re.compile(r"(?i)\bComplex(?:o|a)?\s*:\s*(yes|sim|no|n[aã]o)(?:\s*[—–\-]\s*([^\n·]+))?")
FILES_LINE_RE = re.compile(r"(?mi)^-\s*(?:Files|Arquivos)\s*:\s*(.+)$")
SURVEY_SP_RE = re.compile(r"\b(\d+)\s*SP\b", re.I)


def detect_host(cfg: dict | None = None, host_override: str = "", chat_override: str = "") -> tuple[str, str]:
    """Detects (host, chat_provider): `t3-code` when T3CODE_THREAD_ID or CLAUDE_CODE_ENTRYPOINT=t3-code is set,
    otherwise the chat provider's native surface."""
    chat = (chat_override or "").strip().lower()
    if not chat:
        if os.environ.get("CLAUDECODE") == "1":
            chat = "claude"
        elif os.environ.get("CODEX_THREAD_ID"):
            chat = "codex"
        elif os.environ.get("GEMINI_CLI") or os.environ.get("GEMINI_SESSION_ID"):
            chat = "gemini"
        else:
            chat = (cfg or {}).get("provider", {}).get("name") or "claude"
    host = (host_override or "").strip().lower()
    if not host:
        if os.environ.get("T3CODE_THREAD_ID") or os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "t3-code":
            host = "t3-code"
        elif chat == "claude":
            host = "claude-code"
        else:
            host = chat
    return host, chat


def host_info(cfg: dict | None = None, host_override: str = "", chat_override: str = "") -> dict:
    """Structured host snapshot (`aidw.py host`): host, provider, surface, thread."""
    host, provider = detect_host(cfg, host_override, chat_override)
    surface = os.environ.get("CLAUDE_CODE_ENTRYPOINT") or ("cli" if host != "t3-code" else "t3-code")
    out = {"host": host, "provider": provider, "surface": surface}
    if thread := os.environ.get("T3CODE_THREAD_ID"):
        out["thread"] = thread
    return out


def host_command(cfg: dict | None, args: argparse.Namespace) -> int:
    info = host_info(cfg)
    if getattr(args, "json", False):
        print(json.dumps(info, ensure_ascii=False))
    else:
        print(json.dumps(info, ensure_ascii=False))
    return 0


def t3_capabilities_file(ctx: dict | None) -> Path | None:
    for p in (state_dir(ctx) / T3_CAPS_FILE_NAME, ROOT / "state" / T3_CAPS_FILE_NAME):
        if p.is_file():
            return p
    return None


def ensure_t3_capabilities(ctx: dict | None) -> tuple[Path | None, bool]:
    """Returns existing `t3-capabilities.json` or fetches live T3 capabilities via ACP bridge when available."""
    if p := t3_capabilities_file(ctx):
        return p, False
    data, _ = t3_mcp_call("orchestrator_capabilities", {}, direct=True)
    if isinstance(data, dict) and data.get("providers"):
        rendered = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        target = state_dir(ctx) / T3_CAPS_FILE_NAME
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered, encoding="utf-8")
        shared = ROOT / "state" / T3_CAPS_FILE_NAME
        try:
            if shared.resolve() != target.resolve():
                shared.parent.mkdir(parents=True, exist_ok=True)
                shared.write_text(rendered, encoding="utf-8")
        except OSError:
            pass
        return target, True
    return None, False


def worktree_fingerprint(worktree: Path) -> dict:
    """Deterministic fingerprint of a worktree's working tree and index (`git status`, `git diff`, `git diff --cached`)."""
    import hashlib
    wt = worktree.resolve()
    status_p = git_proc(wt, "status", "--porcelain=v1", "-uall")
    if status_p.returncode != 0:
        return {"ok": False, "error": f"not a git worktree: {wt.as_posix()} ({status_p.stderr.strip()})"}
    diff_p = git_proc(wt, "diff", "--no-color")
    staged_p = git_proc(wt, "diff", "--cached", "--no-color")
    stat_p = git_proc(wt, "diff", "--stat")
    status_lines = [ln for ln in status_p.stdout.splitlines() if ln.strip()]
    h = hashlib.sha256()
    h.update(status_p.stdout.encode("utf-8", errors="replace"))
    h.update(b"\x00DIFF\x00")
    h.update(diff_p.stdout.encode("utf-8", errors="replace"))
    h.update(b"\x00STAGED\x00")
    h.update(staged_p.stdout.encode("utf-8", errors="replace"))
    # Include untracked file contents so a read-only agent adding or editing an untracked file is also caught.
    for ln in status_lines:
        if ln.startswith("?? "):
            rel_f = ln[3:].strip().strip('"')
            fp = wt / rel_f
            h.update(b"\x00UNTRACKED\x00" + rel_f.encode("utf-8", errors="replace") + b"\x00")
            if fp.is_file():
                h.update(fp.read_bytes())
    return {"ok": True, "worktree": wt.as_posix(), "hash": h.hexdigest(), "status": status_lines,
            "diff_stat": stat_p.stdout.strip()}


def guard_snapshot(worktree: Path, demand_dir: Path, label: str = "default") -> dict:
    """Records the pre-delegation fingerprint of a worktree before a read-only cross-provider agent runs."""
    fp = worktree_fingerprint(worktree)
    if not fp.get("ok"):
        return fp
    demand_dir.mkdir(parents=True, exist_ok=True)
    snap_file = demand_dir / GUARD_SNAPSHOT_FILE
    try:
        data = json.loads(snap_file.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except (OSError, json.JSONDecodeError):
        data = {}
    key = f"{label}:{fp['worktree'].lower()}"
    entry = {"at": datetime.now().isoformat(timespec="seconds"), "label": label,
             "worktree": fp["worktree"], "hash": fp["hash"], "status": fp["status"]}
    data[key] = entry
    data["_last"] = entry
    write_json_atomic(snap_file, data)
    return {"ok": True, "action": "snapshot", "file": snap_file.as_posix(), **entry}


def guard_check(worktree: Path, demand_dir: Path, label: str = "default") -> dict:
    """Compares the current worktree state against the saved snapshot. If anything changed, returns `state: agent_wrote`."""
    fp = worktree_fingerprint(worktree)
    if not fp.get("ok"):
        return fp
    snap_file = demand_dir / GUARD_SNAPSHOT_FILE
    try:
        data = json.loads(snap_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"ok": False, "error": f"no guard snapshot found in {snap_file.as_posix()} (run `guard snapshot` first)"}
    key = f"{label}:{fp['worktree'].lower()}"
    before = data.get(key) or data.get("_last")
    if not isinstance(before, dict):
        return {"ok": False, "error": f"no guard snapshot for {fp['worktree']} in {snap_file.as_posix()}"}
    changed = before.get("hash") != fp["hash"]
    if not changed:
        return {"ok": True, "changed": False, "state": None, "worktree": fp["worktree"], "hash": fp["hash"]}
    added_status = [ln for ln in fp["status"] if ln not in set(before.get("status") or [])]
    return {"ok": False, "changed": True, "state": "agent_wrote", "worktree": fp["worktree"],
            "before_hash": before.get("hash"), "after_hash": fp["hash"],
            "status": fp["status"], "new_status": added_status, "diff_stat": fp["diff_stat"]}


def guard_command(cfg: dict, args: argparse.Namespace) -> int:
    ctx = load_context(cfg, Report(quiet=True))
    ddir = resolve_demand_dir(ctx, args.demand)
    wt = Path(args.worktree).resolve()
    label = getattr(args, "label", None) or "default"
    if args.guard_action == "snapshot":
        res = guard_snapshot(wt, ddir, label=label)
        print(json.dumps(res, ensure_ascii=False, indent=2) if args.json else json.dumps(res, ensure_ascii=False))
        return 0 if res.get("ok") else 2
    res = guard_check(wt, ddir, label=label)
    print(json.dumps(res, ensure_ascii=False, indent=2) if args.json else json.dumps(res, ensure_ascii=False))
    if res.get("changed"):
        return 1
    return 0 if res.get("ok") else 2


def extract_signal_tokens(text: str) -> list[str]:
    """Normalizes known complexity signal tokens from a signals=[...] list or free-text reason."""
    found: list[str] = []
    cleaned = re.sub(r"[\[\](),;]", " ", text.lower())
    for raw in cleaned.split():
        tok = raw.strip("`'\" .:")
        if not tok or tok in ("none", "nenhum", "nenhuma", "no", "nao", "não"):
            continue
        mapped = SIGNAL_ALIASES.get(tok)
        if mapped and mapped not in found:
            found.append(mapped)
    return found


def parse_plan_deliveries(text: str) -> dict[str, dict]:
    """Parses delivery blocks (`### E1 — <system>: ...`) from a plan file, returning per-delivery
    `{system, files, systems, signals, legacy_complex}`."""
    matches = list(DELIVERY_HEAD_RE.finditer(text))
    if not matches:
        return {}
    deliveries: dict[str, dict] = {}
    all_systems: set[str] = set()
    for i, m in enumerate(matches):
        did = m.group(1).upper()
        title = m.group(2).strip()
        system = title.split(":", 1)[0].strip() if ":" in title else title
        if system:
            all_systems.add(system.lower())
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        block = text[m.end():end]
        files_count: int | None = None
        systems_count: int | None = None
        signals: list[str] = []
        legacy_complex = False
        if cm := COMPLEXITY_LINE_RE.search(block):
            line = cm.group(1)
            if fm := re.search(r"\b(?:files|arquivos)\s*=\s*(\d+)", line, re.I):
                files_count = int(fm.group(1))
            if sm := re.search(r"\b(?:systems|sistemas)\s*=\s*(\d+)", line, re.I):
                systems_count = int(sm.group(1))
            if sigm := re.search(r"\b(?:signals|sinais)\s*=\s*\[([^\]]*)\]", line, re.I):
                signals = extract_signal_tokens(sigm.group(1))
            else:
                signals = extract_signal_tokens(line)
        if lm := LEGACY_COMPLEX_RE.search(block):
            if lm.group(1).lower() in ("yes", "sim"):
                legacy_complex = True
                extra = extract_signal_tokens(lm.group(2) or "")
                for s in extra:
                    if s not in signals:
                        signals.append(s)
                if not extra and "plan_complex" not in signals:
                    signals.append("plan_complex")
        if files_count is None:
            file_paths: set[str] = set()
            for fl in FILES_LINE_RE.finditer(block):
                for fp in re.findall(r"`([^`]+)`", fl.group(1)):
                    path_only = fp.split(":", 1)[0].strip()
                    if path_only and ("/" in path_only or "\\" in path_only or "." in path_only):
                        file_paths.add(path_only)
            if file_paths:
                files_count = len(file_paths)
        deliveries[did] = {"id": did, "system": system, "files": files_count, "systems": systems_count,
                           "signals": signals, "legacy_complex": legacy_complex}
    total_systems = max(1, len(all_systems))
    for d in deliveries.values():
        if d["systems"] is None:
            d["systems"] = 1
        d["plan_systems"] = total_systems
    return deliveries


def current_plan_file(demand_dir: Path) -> Path | None:
    """The current plan file in a demand folder (`plan-<id>.md` without `-vN`, else highest `-vN`)."""
    if not demand_dir.is_dir():
        return None
    plans = sorted(p for p in demand_dir.glob("plan-*.md") if not p.name.startswith("plan-review-"))
    if not plans:
        return None
    plain = [p for p in plans if not re.search(r"-v\d+(?:\.\d+)?\.md$", p.name)]
    return plain[-1] if plain else plans[-1]


def load_demand_routes(demand_dir: Path | None) -> dict:
    if not demand_dir:
        return {}
    path = demand_dir / ROUTES_FILE_NAME
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_demand_route(demand_dir: Path, decision: dict) -> Path:
    data = load_demand_routes(demand_dir)
    active = data.get("active") if isinstance(data.get("active"), dict) else {}
    history = data.get("history") if isinstance(data.get("history"), list) else []
    record_item = {
        "at": datetime.now().isoformat(timespec="seconds"),
        "role": decision["role"],
        "agent": decision["agent"],
        "delivery": decision["delivery"],
        "round": decision["round"],
        "kind": decision["kind"],
        "level": decision["level"],
        "signals": decision["signals"],
        "tier": decision["tier"],
        "provider": decision["provider"],
        "model": decision["model"],
        "model_id": decision["model_id"],
        "effort": decision["effort"],
        "method": decision["method"],
        "reason": decision["reason"],
    }
    active[decision["role"]] = record_item
    history.append(record_item)
    data = {"updated_at": record_item["at"], "active": active, "history": history[-200:]}
    path = demand_dir / ROUTES_FILE_NAME
    write_json_atomic(path, data)
    return path


def resolve_demand_dir(ctx: dict | None, demand: str | None) -> Path | None:
    if not demand:
        return None
    p = Path(demand)
    if p.is_dir() or p.is_absolute() or "/" in demand or "\\" in demand:
        return p.resolve()
    return (state_dir(ctx) / demand).resolve()


def parse_demand_complexity(demand_dir: Path | None, delivery: str = "", role: str = "") -> dict:
    """Collects objective complexity signals from a demand folder: plan deliveries, survey SP, card type,
    previous coder provider (for cross-provider review), first-round provider (for round stickiness), and
    failed fix count."""
    info: dict = {"files": None, "systems": None, "signals": [], "story_points": None, "card_type": "",
                  "dev_provider": None, "first_round_provider": None, "failed_fixes": 0, "delivery_found": False}
    if not demand_dir or not demand_dir.is_dir():
        return info
    demand_json = demand_dir / "demand.json"
    if demand_json.is_file():
        try:
            dm = json.loads(demand_json.read_text(encoding="utf-8"))
            did = str(dm.get("id") or demand_dir.name).lower()
            prefix = did.split("-", 1)[0] if "-" in did else ""
            if prefix in ("bug", "us", "dt", "feat", "fix", "pr", "lv", "inv"):
                info["card_type"] = prefix
        except (OSError, json.JSONDecodeError):
            pass
    plan = current_plan_file(demand_dir)
    if plan:
        deliveries = parse_plan_deliveries(plan.read_text(encoding="utf-8", errors="replace"))
        wanted = delivery.strip().upper()
        if wanted and wanted in deliveries:
            d = deliveries[wanted]
            info.update(files=d["files"], systems=d["systems"], signals=list(d["signals"]), delivery_found=True)
        elif deliveries:
            all_sigs: list[str] = []
            total_files = 0
            has_files = False
            max_sys = 1
            for d in deliveries.values():
                for s in d["signals"]:
                    if s not in all_sigs:
                        all_sigs.append(s)
                if d["files"] is not None:
                    total_files += d["files"]
                    has_files = True
                max_sys = max(max_sys, d["systems"], d["plan_systems"])
            info.update(files=total_files if has_files else None, systems=max_sys, signals=all_sigs,
                        delivery_found=not wanted)
    for sf in sorted(demand_dir.glob("survey-*.md")):
        if m := SURVEY_SP_RE.search(sf.read_text(encoding="utf-8", errors="replace")):
            info["story_points"] = int(m.group(1))
            break
    routes = load_demand_routes(demand_dir)
    hist = routes.get("history") if isinstance(routes.get("history"), list) else []
    wanted_del = delivery.strip().upper()
    for entry in reversed(hist):
        if entry.get("role") == "coder" and (not wanted_del or entry.get("delivery", "").upper() == wanted_del):
            info["dev_provider"] = entry.get("provider")
            break
    if role:
        for entry in hist:
            if entry.get("role") == role and entry.get("round", 1) == 1 and (
                not wanted_del or entry.get("delivery", "").upper() == wanted_del
            ):
                info["first_round_provider"] = entry.get("provider")
                break
    metrics_file = demand_dir / "metrics.md"
    if metrics_file.is_file():
        for line in metrics_file.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.startswith("| 2"):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 6 and cells[5] in ("implementation_failed", "tests_failed"):
                info["failed_fixes"] += 1
    return info


def classify_complexity(role: str, ctx_signals: dict, kind: str = "default", round_num: int = 1,
                        extra_signals: list[str] | None = None) -> tuple[str, list[str]]:
    """Deterministic per-delegation complexity level (`light` | `standard` | `complex`) and its signal list."""
    signals = list(ctx_signals.get("signals") or [])
    for s in extra_signals or []:
        for tok in extract_signal_tokens(s) or [s.strip().lower()]:
            if tok and tok not in signals:
                signals.append(tok)
    files = ctx_signals.get("files")
    systems = ctx_signals.get("systems")
    sp = ctx_signals.get("story_points")
    failed = int(ctx_signals.get("failed_fixes") or 0)
    card_type = ctx_signals.get("card_type") or ""
    kind_norm = (kind or "default").strip().lower()

    reasons = list(signals)
    if files is not None:
        reasons.append(f"files={files}")
    if systems is not None and systems > 1:
        reasons.append(f"systems={systems}")
    if sp is not None:
        reasons.append(f"sp={sp}")
    if failed:
        reasons.append(f"failed_fixes={failed}")
    if card_type:
        reasons.append(f"type={card_type}")
    if kind_norm != "default":
        reasons.append(f"kind={kind_norm}")
    if round_num > 1:
        reasons.append(f"round={round_num}")

    has_high_risk = any(s in HIGH_RISK_SIGNALS or s == "plan_complex" for s in signals)

    if role in ("explorer", "researcher") and kind_norm in ("survey", "deep"):
        return "complex", reasons
    if has_high_risk:
        return "complex", reasons
    if (systems is not None and systems >= 2) or (files is not None and files >= 8) or (sp is not None and sp >= 8):
        return "complex", reasons
    if failed >= 2:
        return "complex", reasons

    if role == "reviewer" and (round_num > 1 or kind_norm in ("fix", "trivial")):
        if kind_norm == "trivial" and failed == 0:
            return "light", reasons
        if files is not None and 0 < files <= 2 and failed == 0 and kind_norm != "default":
            return "light", reasons
        return "standard", reasons

    if failed >= 1:
        return "standard", reasons
    if kind_norm in ("light", "trivial", "fix", "plan-fix"):
        return "light", reasons
    if files is not None and 0 < files <= 2 and (systems is None or systems <= 1) and (sp is None or sp <= 2):
        return "light", reasons
    return "standard", reasons


def enforce_floor(row: dict, tier: str, effort: str) -> tuple[str, str, bool]:
    """Never lets tier or effort drop below the role's floor."""
    floor = row.get("floor")
    if not isinstance(floor, dict):
        return tier, effort, False
    f_tier, f_effort = floor["tier"], floor["effort"]
    cur = (TIER_ORDER[tier], EFFORT_ORDER[effort])
    min_val = (TIER_ORDER[f_tier], EFFORT_ORDER[f_effort])
    if cur < min_val:
        return f_tier, f_effort, True
    return tier, effort, False


def clamp_effort(effort: str, supported: list[str]) -> str:
    if not supported:
        return ""
    if effort in supported:
        return effort
    target = EFFORT_ORDER.get(effort, 1)
    best = min(supported, key=lambda e: abs(EFFORT_ORDER.get(e, 1) - target))
    return best


def role_provider_preferences(cfg: dict, role: str) -> list[str]:
    profile = cfg.get("execution", {}).get("profile") or DEFAULT_EXECUTION_PROFILE
    custom = (cfg.get("routing") or {}).get(role)
    if custom:
        return list(custom)
    return list(PROFILE_PREFERENCES.get(profile, PROFILE_PREFERENCES["native"]).get(role, ["chat"]))


def compute_route(cfg: dict, catalog: dict, routing: dict, role_arg: str, *,
                  demand_dir: Path | None = None, delivery: str = "", round_num: int = 1,
                  kind: str = "default", raise_to: str = "", reason: str = "",
                  dev_provider: str = "", host_override: str = "", chat_override: str = "",
                  capabilities: dict | None = None, extra_signals: list[str] | None = None,
                  resolved: dict | None = None, save: bool = True) -> dict:
    """Computes the deterministic routing decision for one delegation: complexity level, tier, effort, floor,
    provider (honoring profile, cross-provider review and round stickiness), model (newest of the family, never
    chat_only), delegation method (native | t3 | executor) and reason."""
    role = None
    wanted = slugify(role_arg.rsplit(":", 1)[-1])
    if wanted in DELEGATED_ROLES:
        role = wanted
    elif resolved:
        for r, a in resolved.items():
            if r != ORCHESTRATOR and wanted in (r, a["name"]):
                role = r
                break
    if role is None:
        return {"ok": False, "error": f"unknown role or agent {role_arg!r} (valid roles: {', '.join(DELEGATED_ROLES)})"}

    host, chat_provider = detect_host(cfg, host_override, chat_override)
    profile = cfg.get("execution", {}).get("profile") or DEFAULT_EXECUTION_PROFILE
    ctx_signals = parse_demand_complexity(demand_dir, delivery=delivery, role=role)
    if dev_provider:
        ctx_signals["dev_provider"] = dev_provider.strip().lower()
    computed_level, signals = classify_complexity(role, ctx_signals, kind=kind, round_num=round_num,
                                                  extra_signals=extra_signals)
    level = computed_level
    raised = False
    if raise_to:
        norm_target = LEVEL_ALIASES.get(raise_to.strip().lower())
        if not norm_target:
            return {"ok": False, "error": f"unknown complexity level {raise_to!r} (use: {', '.join(COMPLEXITY_LEVELS)})"}
        if not (reason or "").strip():
            return {"ok": False, "error": "--raise-to requires a non-empty --reason"}
        diff = COMPLEXITY_ORDER[norm_target] - COMPLEXITY_ORDER[computed_level]
        if diff < 0:
            return {"ok": False, "error": f"cannot lower complexity from {computed_level!r} to {norm_target!r} "
                                          "(the orchestrator may only raise one level, never lower)"}
        if diff > 1:
            return {"ok": False, "error": f"cannot jump from {computed_level!r} to {norm_target!r} "
                                          "(raise at most one level at a time)"}
        if diff == 1:
            level = norm_target
            raised = True

    matrix = routing_matrix(routing)
    is_fix_review = role == "reviewer" and (round_num > 1 or (kind or "").strip().lower() in ("fix", "trivial"))
    matrix_key = "reviewer_fix" if is_fix_review else role
    row = matrix[matrix_key]
    spec = row[level]
    tier, effort, floor_applied = enforce_floor(row, spec["tier"], spec["effort"])

    raw_prefs = role_provider_preferences(cfg, role)
    prefs: list[str] = []
    for p in raw_prefs:
        actual = chat_provider if p == "chat" else p
        if actual not in prefs:
            prefs.append(actual)

    skipped: list[dict] = []
    warnings: list[str] = []

    if profile == "personal" and "claude" in prefs:
        prefs = [p for p in prefs if p != "claude"]
        skipped.append({"provider": "claude", "reason": "profile 'personal' never selects Claude"})

    configured = [p for p in (cfg.get("execution", {}).get("providers") or []) if p in EXECUTION_PROVIDERS]
    if profile == "personal":
        configured = [p for p in configured if p != "claude"]
    if configured:
        allowed_set = set(configured)
        kept = []
        for p in prefs:
            if p in allowed_set:
                kept.append(p)
            else:
                skipped.append({"provider": p, "reason": "not enabled in [execution] providers"})
        prefs = kept
        if not prefs and profile == "native" and chat_provider in allowed_set:
            prefs = [chat_provider]

    # Round stickiness: keep round 1's provider when still authorized and available.
    sticky = ctx_signals.get("first_round_provider")
    if round_num > 1 and sticky and sticky in prefs:
        prefs = [sticky, *[p for p in prefs if p != sticky]]

    # Cross-provider review: when the top preference matches the coder's provider, try the next
    # preference first without promoting lower-priority fallbacks ahead of earlier providers.
    dev_prov = ctx_signals.get("dev_provider")
    if (role == "reviewer" and dev_prov and not (round_num > 1 and sticky)
            and len(prefs) > 1 and prefs[0] == dev_prov):
        prefs = [prefs[1], prefs[0], *prefs[2:]]

    provider_cache = {p: resolve_provider_models(p, cfg, catalog, capabilities, chat_provider)
                      for p in set(prefs) | {chat_provider}}

    chosen_provider = None
    chosen_model = None
    for p in prefs:
        info = provider_cache[p]
        if not info["available"]:
            skipped.append({"provider": p, "reason": info["reason"] or f"{p} unavailable"})
            continue
        tm = info["tiers"].get(tier)
        if not tm:
            skipped.append({"provider": p, "reason": f"no model for tier {tier!r} in {p} catalog"})
            continue
        chosen_provider = p
        chosen_model = tm
        break

    if chosen_provider is None:
        # Safe fallback: chat provider unless personal forbids Claude.
        if not (profile == "personal" and chat_provider == "claude"):
            fb = provider_cache.get(chat_provider)
            if fb and fb["available"] and fb["tiers"].get(tier):
                chosen_provider = chat_provider
                chosen_model = fb["tiers"][tier]
                warnings.append(f"fell back to chat provider {chat_provider} (preferred providers unavailable)")
        if chosen_provider is None:
            return {"ok": False, "error": f"no available provider for role {role!r} tier {tier!r} in profile "
                                          f"{profile!r}", "skipped": skipped}

    if role == "reviewer" and dev_prov and chosen_provider == dev_prov:
        warnings.append(f"same-provider review ({chosen_provider}): preferred cross-provider unavailable; "
                        "use a fresh reviewer")

    eff_final = clamp_effort(effort, chosen_model.get("efforts") or [])
    if chosen_provider == chat_provider:
        method = "native"
    elif host == "t3-code":
        method = "t3"
    else:
        method = "executor"

    agent_info = (resolved or {}).get(role) or {"name": DEFAULT_NAMES.get(role, role),
                                                "display": DEFAULT_NAMES.get(role, role).capitalize()}
    ns = f"{plugin_name()}:" if chosen_provider == "claude" else (CODEX_NS if chosen_provider == "codex" else "")
    reason_parts = [f"level={level}" + (f" ({', '.join(signals)})" if signals else "")]
    if raised:
        reason_parts.append(f"raised from {computed_level}: {reason.strip()}")
    if floor_applied:
        reason_parts.append(f"floor applied ({row['floor']['tier']} {row['floor']['effort']})")
    if round_num > 1 and sticky and chosen_provider == sticky:
        reason_parts.append(f"kept round-1 provider {sticky}")
    elif role == "reviewer" and dev_prov and chosen_provider != dev_prov:
        reason_parts.append(f"cross-provider review (dev={dev_prov})")
    reason_parts.append(f"profile={profile} -> {chosen_provider} {chosen_model['model_id']} {eff_final or '—'} ({method})")
    if skipped:
        reason_parts.append("skipped: " + "; ".join(f"{s['provider']} ({s['reason']})" for s in skipped))

    decision = {
        "ok": True,
        "host": host,
        "chat_provider": chat_provider,
        "profile": profile,
        "role": role,
        "agent": agent_info["name"],
        "display": agent_info["display"],
        "delivery": delivery.strip().upper(),
        "round": round_num,
        "kind": (kind or "default").strip().lower(),
        "level": level,
        "computed_level": computed_level,
        "raised": raised,
        "signals": signals,
        "tier": tier,
        "effort": eff_final,
        "floor_applied": floor_applied,
        "provider": chosen_provider,
        "t3_provider": provider_cache[chosen_provider]["t3_provider"],
        "effort_option": provider_cache[chosen_provider]["effort_option"],
        "model": chosen_model["family"] if chosen_provider == "claude" else chosen_model["model_id"],
        "model_id": chosen_model["model_id"],
        "model_label": chosen_model["label"],
        "model_name": chosen_model["name"],
        "method": method,
        "subagent_type": f"{ns}{agent_info['name']}" if method == "native" else agent_info["name"],
        "skipped": skipped,
        "warnings": warnings,
        "reason": "; ".join(reason_parts),
    }
    if save and demand_dir is not None:
        demand_dir.mkdir(parents=True, exist_ok=True)
        decision["routes_file"] = save_demand_route(demand_dir, decision).as_posix()
    return decision


def models_command(cfg: dict, catalog: dict, args: argparse.Namespace) -> int:
    """`aidw.py models`: shows the model family ruler, resolved newest models per provider, chat-only families
    and warns about any unknown/new family found in the environment catalog."""
    ctx = load_context(cfg, Report(quiet=True))
    host, chat = detect_host(cfg)
    caps_path = getattr(args, "capabilities", None) or (ensure_t3_capabilities(ctx)[0] if host == "t3-code" else None)
    caps = load_capabilities(caps_path)
    providers = ["claude", "codex", "gemini"]
    data = {p: resolve_provider_models(p, cfg, catalog, caps, chat) for p in providers}
    if getattr(args, "json", False):
        print(json.dumps({"chat_provider": chat, "providers": data}, ensure_ascii=False, indent=2))
        return 0
    heading("Model ruler (Claude as reference: top=Opus, mid=Sonnet, fast=Haiku)")
    for p, info in data.items():
        status = f"available ({info['source']})" if info["available"] else f"unavailable ({info['reason']})"
        print(f"\n  {info['label']} [{p}] — {status}")
        for tier in ("top", "mid", "fast"):
            fam = info["ruler"].get(tier) or "—"
            res = info["tiers"].get(tier)
            resolved_str = res["model_id"] if res else "not in catalog"
            print(f"    {tier:<6} family {fam:<10} -> {resolved_str}")
        if info["chat_only"]["families"]:
            found = ", ".join(info["chat_only"]["models"]) or "none in catalog"
            print(f"    chat-only (never for agents): {', '.join(info['chat_only']['families'])} ({found})")
        for fam, slugs in info["unknown_families"].items():
            print(f"    [warn] new family {fam!r} not in the ruler ({', '.join(slugs)}). "
                  f"Assign it in aidw.config.toml: [models.{p}] top|mid|fast = {fam!r} "
                  f"(or chat_only = [{fam!r}])")
    return 0


def route_report_data(cfg: dict, ctx: dict | None) -> dict:
    """Calibration report across demands: level × provider × role × delegations × kept findings × review rounds × cost."""
    sdir = state_dir(ctx)
    buckets: dict[tuple[str, str, str], dict] = {}
    triage_kept_re = re.compile(r"\b(?:keep|kept|fix|fixed|corrigir|corrigido|manter|mantido|publicar|sim)\b", re.I)
    triage_disc_re = re.compile(r"\b(?:discard|drop|rejected|descartar|descartado|recusado|n[aã]o publicar)\b", re.I)

    def infer_provider(model_id: str) -> str:
        m = (model_id or "").lower()
        if any(k in m for k in ("claude", "opus", "sonnet", "haiku", "fable")):
            return "claude"
        if any(k in m for k in ("gpt", "sol", "terra", "luna", "astra", "codex")):
            return "codex"
        if any(k in m for k in ("gemini", "carbon", "neon", "hydrogen")):
            return "gemini"
        return "other"

    if sdir.is_dir():
        for folder in sorted(p for p in sdir.iterdir() if p.is_dir()):
            metrics = folder / "metrics.md"
            if not metrics.is_file():
                continue
            routes = load_demand_routes(folder)
            hist = routes.get("history") if isinstance(routes.get("history"), list) else []
            kept = discarded = 0
            review_rounds = len(list(folder.glob("review-*-r*.md")))
            for tf in folder.glob("triage-*.md"):
                for line in tf.read_text(encoding="utf-8", errors="replace").splitlines():
                    if not line.startswith("|") or line.startswith("|---"):
                        continue
                    cols = [c.strip() for c in line.strip().strip("|").split("|")]
                    if len(cols) >= 2 and re.match(r"^[A-Z]\d+-", cols[0]):
                        decision = cols[1] if len(cols) == 2 else " ".join(cols[1:3])
                        if triage_disc_re.search(decision):
                            discarded += 1
                        elif triage_kept_re.search(decision):
                            kept += 1
            demand_counted: set[tuple[str, str, str]] = set()
            for line in metrics.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.startswith("| 2"):
                    continue
                c = [x.strip() for x in line.strip().strip("|").split("|")]
                if len(c) < 12:
                    continue
                agent, model_id, cost_s = c[1], c[2], c[10]
                level = c[12] if len(c) >= 13 and c[12] not in ("", "—") else "unrecorded"
                provider = infer_provider(model_id)
                for h in hist:
                    if h.get("agent") == agent and h.get("model_id") == model_id:
                        provider = h.get("provider") or provider
                        if level == "unrecorded" and h.get("level"):
                            level = h["level"]
                        break
                key = (level, provider, agent)
                b = buckets.setdefault(key, {"level": level, "provider": provider, "agent": agent,
                                             "delegations": 0, "review_rounds": 0, "kept_findings": 0,
                                             "discarded_findings": 0, "cost_usd": 0.0, "tokens": 0})
                b["delegations"] += 1
                try:
                    if cost_s not in ("", "—"):
                        b["cost_usd"] += float(cost_s.replace("$", "").replace(",", "."))
                except ValueError:
                    pass
                for tok_s in (c[8], c[9]):
                    clean = re.sub(r"[^\d]", "", tok_s)
                    if clean:
                        b["tokens"] += int(clean)
                if key not in demand_counted:
                    b["review_rounds"] += review_rounds
                    b["kept_findings"] += kept
                    b["discarded_findings"] += discarded
                    demand_counted.add(key)
    rows = sorted(buckets.values(), key=lambda r: (r["level"], r["provider"], r["agent"]))
    for r in rows:
        r["cost_usd"] = round(r["cost_usd"], 4)
    return {"state_dir": sdir.as_posix(), "rows": rows}


def route_command(cfg: dict, catalog: dict, args: argparse.Namespace) -> int:
    """`aidw.py route`: resolves provider, model, effort and method before each delegation (`--role`),
    shows the session table (`--session`), or prints the calibration report (`--report`)."""
    rep = Report(quiet=True)
    ctx = load_context(cfg, rep)
    resolved = resolve(cfg, catalog, ctx, available_skills(ctx, rep), rep)
    routing = load_routing(rep, ctx)
    host_now, _ = detect_host(cfg, getattr(args, "host", "") or "", getattr(args, "chat_provider", "") or "")
    caps_path = getattr(args, "capabilities", None) or (ensure_t3_capabilities(ctx)[0] if host_now == "t3-code" else None)
    caps = load_capabilities(caps_path)

    if getattr(args, "report", False):
        data = route_report_data(cfg, ctx)
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return 0
        heading(f"Routing calibration report ({data['state_dir']})")
        if not data["rows"]:
            print("  No delegation metrics found yet.")
            return 0
        print(f"  {'LEVEL':<11} {'PROVIDER':<10} {'AGENT':<14} {'CALLS':>5} {'ROUNDS':>6} {'KEPT':>5} {'DISC':>5} "
              f"{'TOKENS':>10} {'COST':>8}")
        for r in data["rows"]:
            print(f"  {r['level']:<11} {r['provider']:<10} {r['agent']:<14} {r['delegations']:>5} "
                  f"{r['review_rounds']:>6} {r['kept_findings']:>5} {r['discarded_findings']:>5} "
                  f"{r['tokens']:>10,} ${r['cost_usd']:>7.4f}")
        return 0

    if getattr(args, "session", False):
        host, chat = detect_host(cfg, getattr(args, "host", "") or "", getattr(args, "chat_provider", "") or "")
        rows = []
        for role in DELEGATED_ROLES:
            if not resolved.get(role, {}).get("enabled", True):
                continue
            r_std = compute_route(cfg, catalog, routing, role, host_override=host, chat_override=chat,
                                  capabilities=caps, resolved=resolved, save=False)
            r_cpx = compute_route(cfg, catalog, routing, role, host_override=host, chat_override=chat,
                                  capabilities=caps, resolved=resolved, extra_signals=["contract"], save=False)
            rows.append({"role": role, "agent": resolved[role]["name"],
                         "preferences": role_provider_preferences(cfg, role),
                         "standard": r_std, "complex": r_cpx})
        if args.json:
            print(json.dumps({"host": host, "chat_provider": chat, "profile": cfg["execution"]["profile"],
                              "providers": execution_providers(cfg), "roles": rows}, ensure_ascii=False, indent=2))
            return 0
        print(f"Host: {host} · chat: {chat} · profile: {cfg['execution']['profile']} · "
              f"providers: {', '.join(execution_providers(cfg))}")
        print(f"\n  {'ROLE':<12} {'PREFERENCES':<26} {'STANDARD':<32} {'COMPLEX'}")
        for item in rows:
            prefs = " -> ".join(item["preferences"])
            s = item["standard"]
            c = item["complex"]
            s_m = s["model"] if s.get("provider") == "claude" and s.get("method") == "native" else s.get("model_id")
            c_m = c["model"] if c.get("provider") == "claude" and c.get("method") == "native" else c.get("model_id")
            s_txt = f"{s['provider']} {s_m} {s['effort']} ({s['method']})" if s.get("ok") else s.get("error", "?")
            c_txt = f"{c['provider']} {c_m} {c['effort']} ({c['method']})" if c.get("ok") else c.get("error", "?")
            print(f"  {item['role']:<12} {prefs:<26} {s_txt:<32} {c_txt}")
            for sk in s.get("skipped") or []:
                print(f"               [warn] skipped {sk['provider']}: {sk['reason']}")
        return 0

    if not args.role:
        print(json.dumps({"ok": False, "error": "route needs --role <role> (or --session / --report)"}))
        return 2
    ddir = resolve_demand_dir(ctx, getattr(args, "demand", None))
    decision = compute_route(
        cfg, catalog, routing, args.role,
        demand_dir=ddir, delivery=args.delivery or "", round_num=args.round,
        kind=args.kind or "default", raise_to=args.raise_to or "", reason=args.reason or "",
        dev_provider=args.dev_provider or "", host_override=args.host or "",
        chat_override=args.chat_provider or "", capabilities=caps,
        extra_signals=args.signal or [], resolved=resolved, save=not args.no_save,
    )
    if (decision.get("ok") and host_now == "t3-code" and caps is None
            and any(T3_CAPS_FILE_NAME in (s.get("reason") or "") for s in (decision.get("skipped") or []))):
        decision["needs_capabilities"] = True
        decision["capabilities_path"] = (state_dir(ctx) / T3_CAPS_FILE_NAME).as_posix()
    if args.json:
        print(json.dumps(decision, ensure_ascii=False, indent=2))
    elif not decision.get("ok"):
        print(f"[error] {decision['error']}")
    else:
        shown = decision["model"] if decision["provider"] == "claude" and decision["method"] == "native" else decision["model_id"]
        print(f"Route [{decision['role']}] {decision['subagent_type']} -> "
              f"{decision['provider']} {shown} {decision['effort'] or '—'} ({decision['method']})")
        if decision.get("method") == "t3":
            opt = (f", options={{{decision['effort_option']!r}: {decision['effort']!r}}}"
                   if decision.get("effort") else "")
            print(f"  T3:      delegate_task target={{providerInstanceId: {decision['t3_provider']!r}, "
                  f"model: {decision['model_id']!r}{opt}}} (Claude: mcp__t3-code__delegate_task)")
        print(f"  Level:   {decision['level']}" + (f" (signals: {', '.join(decision['signals'])})" if decision["signals"] else ""))
        print(f"  Reason:  {decision['reason']}")
        for w in decision["warnings"]:
            print(f"  [warn]   {w}")
        if decision.get("needs_capabilities"):
            print(f"[action] T3 Code: {T3_CAPS_FILE_NAME} is missing so preferred cross-provider(s) were skipped "
                  f"— BEFORE delegating, call mcp__t3-code__orchestrator_capabilities (or orchestrator_capabilities), "
                  f"save the JSON to {decision['capabilities_path']}, and re-run this exact aidw.py route command.")
    return 0 if decision.get("ok") else 2


# ---------------------------------------------------------------------------
# Wizard
# ---------------------------------------------------------------------------

def ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        answer = input(f"{prompt}{suffix}: ").strip()
    except EOFError:
        answer = ""
    return answer or default


def confirm(prompt: str, default: bool) -> bool:
    answer = ask(f"{prompt} (y/n)", "y" if default else "n").lower()
    return answer in ("s", "sim", "y", "yes")


def choose(prompt: str, options: list[tuple[str, str]], current: str) -> str:
    print(prompt)
    keys = [k for k, _ in options]
    for i, (key, label) in enumerate(options, 1):
        mark = "  <- current" if key == current else ""
        print(f"  {i}) {label}{mark}")
    default = str(keys.index(current) + 1) if current in keys else "1"
    while True:
        answer = ask("  Choose", default)
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            return keys[int(answer) - 1]
        if answer in keys:
            return answer
        print("  Invalid option.")


def split_answer(answer: str, sep: str = ",") -> list[str]:
    return [s.strip().strip("\"'") for s in answer.split(sep) if s.strip() and s.strip() != "-"]


def normalize_dir(path: str) -> str:
    p = os.path.expanduser(path).replace("\\", "/").rstrip("/")
    return p + "/" if re.fullmatch(r"[A-Za-z]:", p) else p


def ask_project_dirs(cfg: dict, step: str) -> None:
    print(f"{step} Your projects' folders: the folder(s) that hold your Git repositories (e.g. C:/Repos), open to\n"
          "     the orchestrator and every agent. Without one, the agents only see the folder the chat is opened in.")
    current = cfg["workspace"]["project_dirs"]
    answer = ask("  Paths separated by ';' ('-' = none)", "; ".join(current) or "-")
    dirs = []
    for raw in split_answer(answer, ";"):
        p = normalize_dir(raw)
        if Path(p).is_dir() or confirm(f"  {p} does not exist. Keep it anyway?", False):
            dirs.append(p)
    cfg["workspace"]["project_dirs"] = list(dict.fromkeys(dirs))


def ask_new_context(language: str = DEFAULT_LANGUAGE) -> str:
    while True:
        name = ask("  Name of the new context (lowercase, digits and hyphen)").lower()
        if not SLUG_RE.match(name):
            print("  Invalid name.")
        elif (CONTEXTS_DIR / name).exists():
            print(f"  contexts/{name}/ already exists.")
        else:
            break
    description = ask("  Description (e.g. Company X — Squad Y)", name)
    required_env = split_answer(ask("  Required environment variables (comma, '-' = none)", "-"))
    required_mcp = split_answer(ask("  Required MCP servers (comma, '-' = none)", "-"))
    d = create_context(name, description, required_mcp, required_env, language=language)
    print(f"  Created {rel(d)}/ with its own Git repository. Write the rules in it later.")
    return name


def ask_context(cfg: dict, step: str) -> None:
    contexts = list_contexts()
    current = cfg["context"]["active"]
    if current and current not in contexts:
        print(f"  The configured context {current!r} does not exist on this machine (contexts/{current}/).")
        print(f"  To use it, cancel (Ctrl+C), clone its repository into contexts/{current}/ and "
              "run setup again.")
        current = ""
    options = ([("", "none — only AiDW's generic rules (you can add one later)")] + [(c, c) for c in contexts]
               + [("+", "create an empty context now, to fill in by hand")])
    prefix = f"{step} " if step else ""
    print(f"{prefix}Work context: your team's rules (systems, build commands, conventions, board) in "
          "contexts/<name>/.\n"
          "     Your team has one? Clone it into contexts/<name>/ and run setup again. None yet? Pick none and,\n"
          "     later, in a Claude Code chat, run /aidw context create: it reads your repositories and asks you\n"
          "     about them.")
    choice = choose("  Context:", options, current)
    cfg["context"]["active"] = ask_new_context(ui_language(cfg)) if choice == "+" else choice


def installed_providers() -> list[str]:
    return [p for p in PROVIDERS if shutil.which(p)]


def wizard(cfg: dict, catalog: dict) -> dict:
    """The few questions of the user config (plan v4, C4): execution profile and providers, project folders,
    language, the agents' names (optional) and the context. Everything else keeps its default in code."""
    heading("AiDW · configuration")
    print("Enter keeps the current value. Everything can be changed later in aidw.config.toml.\n")
    ask_execution(cfg, "1/5")
    print()
    ask_project_dirs(cfg, "2/5")
    print()
    ask_language(cfg, "3/5")  # before the context: a context created now inherits it
    print()
    ask_agent_names(cfg, "4/5")
    print()
    ask_context(cfg, "5/5")
    return cfg


EXECUTION_PROFILE_HELP = {
    "native": "native   — one tool: the chat's provider runs every step",
    "work": "work     — primary Claude, secondary Gemini (review & docs), Codex fallback",
    "personal": "personal — Codex with Gemini (review & docs); never Claude",
    "custom": "custom   — another combination, set explicitly",
}


def ask_execution(cfg: dict, step: str) -> None:
    """[execution] profile (asked once; default native) and the providers this machine may use."""
    ex = cfg.setdefault("execution", {"profile": DEFAULT_EXECUTION_PROFILE, "providers": []})
    print(f"{step} Execution profile (used by `aidw.py route`):")
    ex["profile"] = choose("  Profile:", [(p, EXECUTION_PROFILE_HELP[p]) for p in EXECUTION_PROFILES],
                           ex.get("profile") if ex.get("profile") in EXECUTION_PROFILES else DEFAULT_EXECUTION_PROFILE)
    found = [p for p in EXECUTION_PROVIDERS if shutil.which(p)]
    current = list(ex.get("providers") or found or [cfg["provider"]["name"]])
    print(f"  Providers this machine may use: {', '.join(EXECUTION_PROVIDERS)} "
          f"(installed: {', '.join(found) or 'none'})")
    while True:
        chosen = split_answer(ask("  Which? (comma)", ",".join(current)))
        unknown = [p for p in chosen if p not in EXECUTION_PROVIDERS]
        if chosen and not unknown:
            break
        print(f"  Unknown: {', '.join(unknown)}." if unknown else "  At least one.")
    ex["providers"] = list(dict.fromkeys(chosen))
    previous = cfg["provider"]["name"]
    if previous not in ex["providers"]:  # the chat's provider: Claude when allowed, otherwise Codex
        cfg["provider"]["name"] = next((p for p in PROVIDERS if p in ex["providers"]), previous)
    if cfg["provider"]["name"] != previous:  # the other provider's models do not apply
        for a in cfg["agents"].values():
            a.pop("model", None)


def ask_agent_names(cfg: dict, step: str) -> None:
    """[agents.<role>] name: optional custom names (accents and spaces allowed)."""
    names = ", ".join(f"{r}={agent_names(r, a)[1]}" for r, a in cfg["agents"].items())
    print(f"{step} Agents' names: {names}")
    if not confirm("  Customize them?", False):
        return
    print("  The name may have accents and spaces (e.g. \"José Reviewer\"); Enter keeps it.")
    for role, a in cfg["agents"].items():
        default = DEFAULT_NAMES.get(role, role)
        while True:
            name = ask(f"    {role} (default {default})", a.get("name") or default).strip()
            slug = slugify(name)
            if SLUG_RE.match(slug) and slug not in RESERVED_NAMES:
                break
            print("    Invalid name: it must start with a letter and cannot be a name reserved by the CLI.")
        if slug == default and name.lower() == default:
            a.pop("name", None)
        else:
            a["name"] = name


def ask_language(cfg: dict, step: str) -> None:
    """[ui] language: the language the orchestrator chat talks to the user in (a context inherits it)."""
    current = ui_language(cfg)
    options = [("en", "English"), ("pt-BR", "Português (Brasil)"), ("other", "other — type a BCP-47 tag (e.g. es)")]
    choice = choose(f"{step} Language of the conversation with you (contexts inherit it):", options,
                    current if current in ("en", "pt-BR") else "other")
    if choice == "other":
        while True:
            tag = ask("  Language tag (BCP-47, e.g. es, fr, pt-PT)", "" if current in ("en", "pt-BR") else current)
            if LANGUAGE_TAG_RE.match(tag.strip()):
                choice = tag.strip()
                break
            print("  Invalid tag: letters, digits and hyphens, e.g. es or pt-PT.")
    cfg["ui"]["language"] = choice


def save_config(cfg: dict) -> None:
    """Writes aidw.config.toml and records the active context in state/config.json (it is not in the config)."""
    CONFIG_FILE.write_text(render_config(cfg), encoding="utf-8", newline="\n")
    save_config_state(cfg)
    print(f"\nWrote {rel(CONFIG_FILE)} (active context in {rel(CONFIG_STATE_FILE)}).")


# ---------------------------------------------------------------------------
# New context
# ---------------------------------------------------------------------------

def create_context(name: str, description: str, required_mcp: list[str], required_env: list[str],
                   language: str = DEFAULT_LANGUAGE) -> Path:
    """Creates contexts/<name>/ with the minimal structure and its own Git repository. `language` (the AiDW
    [ui] language by default) goes into context.toml: the language of the context's content and of the demand
    artifacts."""
    d = CONTEXTS_DIR / name
    for sub in ("policies", "shared", "agents", "reference", "skills", "tools", "demandas"):
        (d / sub).mkdir(parents=True, exist_ok=True)
        if sub != "agents":
            (d / sub / ".gitkeep").touch()
    mcp_blocks = []
    for server in required_mcp:
        mcp_blocks += ["", f"[mcp.{json.dumps(server)}]",
                       "# Commands shown by `doctor` when the MCP is not registered.",
                       'add = ""        # Claude: claude mcp add --scope user <name> -- <command>',
                       'add_codex = ""  # Codex:  codex mcp add <name> -- <command>']
    (d / "context.toml").write_text("\n".join([
        f"# Work context: {description}.",
        f"# {GENERATED_MARK} setup on {date.today().isoformat()}; edit freely and run "
        "`python aidw.py install`.",
        "# File paths are relative to this folder. In strings, {{root}} is the AiDW root",
        "# and {{context}} is this folder.",
        "",
        f"name = {toml_value(name)}",
        f"description = {toml_value(description)}",
        "# Language of this context's content and of the demand artifacts (plans, reports, reviews; BCP-47 tag).",
        "# Without it, the AiDW [ui] language applies. File names are always English.",
        f"language = {toml_value(language)}",
        "",
        "# Where the demands' specs, plans and reviews live. Relative to the AiDW root.",
        f"state_dir = {toml_value(f'contexts/{name}/demandas')}",
        "",
        "# Folders allowed only with this context (the ones in [workspace] of aidw.config.toml already apply).",
        "additional_dirs = []",
        "",
        "# Checked by `doctor`: variables (presence only) and registered MCP servers.",
        f"required_env = {toml_value(required_env)}",
        f"required_mcp = {toml_value(required_mcp)}",
        "",
        "# Knowledge base: notes linked by [[links]] (Obsidian vault); conventions in conhecimento/README.md.",
        "[knowledge]",
        'dir = "conhecimento"',
        "",
        "[env]",
        "",
        "# One worktree per demand: branch `<prefix><number>-<slug>` and junctions for dependencies outside git.",
        "[worktree]",
        'branch_prefix = "feature/"',
        'link = ["packages", "node_modules"]',
        "",
        "[permissions]",
        "# Claude Code syntax. allow = no prompt · ask = always asks for OK · deny = blocked.",
        "# git_ask = git subcommands that always ask for OK.",
        "allow = []",
        "git_ask = []",
        "ask = []",
        "deny = []",
        "",
        "# What goes into each agent's instructions, besides policies/*.md (always included).",
        "[agents.orchestrator]",
        'include = ["agents/orchestrator.md"]',
        "",
        "# [agents.coder]",
        '# include = ["shared/team-guide.md", "agents/coder.md"]',
        '# skills = ["my-skill"]',
        *mcp_blocks,
    ]) + "\n", encoding="utf-8", newline="\n")
    (d / "agents" / "orchestrator.md").write_text(
        f"# Orchestrator — {description}\n\n"
        "<!-- The orchestrator's rules in this context: systems, repositories, workflow,\n"
        "     approval points. Name agents with {{agent:<role>}}, e.g. {{agent:coder}}. -->\n",
        encoding="utf-8", newline="\n")
    (d / "README.md").write_text(
        f"# Context {name}\n\n{description}.\n\n"
        f"Work rules AiDW uses when it is the active context (`python aidw.py context use {name}`). "
        "A **separate and private** Git repository; AiDW ignores this folder.\n\n"
        "After editing, run `python aidw.py install`.\n",
        encoding="utf-8", newline="\n")
    kb = d / "conhecimento"
    for tipo_dir in KB_TYPES.values():
        (kb / tipo_dir).mkdir(parents=True, exist_ok=True)
        (kb / tipo_dir / ".gitkeep").touch()
    (kb / "README.md").write_text(KB_README_TEMPLATE.read_text(encoding="utf-8").replace("{description}", description),
                                  encoding="utf-8", newline="\n")
    (d / ".obsidian").mkdir(exist_ok=True)  # the vault is the context folder: notes, policies, guides in one graph
    for fname, data in obsidian_config("conhecimento", ["demandas/"]).items():
        (d / ".obsidian" / fname).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                                             encoding="utf-8", newline="\n")
    (d / ".gitignore").write_text(".env\n.env.*\n/demandas/\n/.obsidian/*\n!/.obsidian/graph.json\n!/.obsidian/app.json\n",
                                  encoding="utf-8", newline="\n")
    (d / ".gitattributes").write_text("* text=auto eol=lf\n*.ps1 text eol=crlf\n", encoding="utf-8", newline="\n")
    if shutil.which("git"):
        run(["git", "init", "-b", "main"], cwd=d)
    return d


# ---------------------------------------------------------------------------
# Render
# ---------------------------------------------------------------------------

def read_frontmatter(path: Path) -> tuple[dict[str, str], str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return {}, text
    end = text.index("\n---\n", 4)
    meta = {}
    for line in text[4:end].splitlines():
        key, sep, value = line.partition(":")
        if sep:
            meta[key.strip()] = value.strip()
    return meta, text[end + 5:].lstrip()


class Templater:
    """{{agent:<role>}} → agent name; {{root}}/{{context}} → paths. An unknown role is an error."""

    def __init__(self, resolved: dict, ctx: dict | None, rep: Report, ns: str = "") -> None:
        self.names = {role: ns + a["name"] for role, a in resolved.items()}
        self.ns = ns
        self.vars = path_vars(ctx["dir"] if ctx else None)
        self.rep = rep

    def render(self, text: str, source: Path) -> str:
        def repl(m: re.Match) -> str:
            role = m.group(1)
            if role not in self.names:
                self.rep.error(f"{rel(source)}: placeholder {m.group(0)} uses an unknown role "
                               f"(valid: {', '.join(self.names)})")
                return m.group(0)
            return self.names[role]
        return expand_vars(PLACEHOLDER_RE.sub(repl, text), self.vars)

    def include(self, path: Path) -> str:
        return f"<!-- source: {rel(path)} -->\n\n{self.render(read_frontmatter(path)[1].strip(), path)}"


def csv_field(value: str) -> list[str]:
    return [t.strip() for t in value.split(",") if t.strip()]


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


def runtime_lines(cfg: dict, ctx: dict | None, orchestrator: bool = False) -> list[str]:
    ctx_label = f"`{ctx['name']}` — {ctx['description']}" if ctx else "none"
    dirs = ", ".join(f"`{d}`" for d in project_dirs(cfg, ctx)) or "none configured"
    return [
        f"- Provider: **{PROVIDER_LABEL[cfg['provider']['name']]}** — every agent runs on it",
        f"- Project dirs (search here for repositories): {dirs}",
        f"- State dir: `{state_dir(ctx).as_posix()}`",
        f"- Context: {ctx_label}",
        *([f"- Knowledge base: `{kb_dir(ctx).as_posix()}` (index: `index.md`) — "
           f"`{aidw_command(True)} kb show <system|note>` prints a note with its links and backlinks; "
           f"`{aidw_command(True)} kb search <words>` finds notes"] if kb_dir(ctx) else []),
        *environment_lines(ctx),
        *([] if not orchestrator or cfg["provider"]["name"] == "codex" else
          ["- Session folders (add them to the session in the desktop app, *Workspace*): "
           + ", ".join(f"`{d.as_posix()}`" for d in session_dirs(ctx))]),
        f"- AiDW root: `{ROOT.as_posix()}`",
        *language_lines(cfg, ctx, orchestrator),
    ]


def language_lines(cfg: dict, ctx: dict | None, orchestrator: bool = False) -> list[str]:
    """The language rule of the generated prompts: the orchestrator talks in the UI language and writes the demand
    artifacts in the context's; an agent writes its reports in the context's. File names are always English."""
    ui, content = language_label(ui_language(cfg)), language_label(context_language(cfg, ctx))
    if orchestrator:
        return [f"- Language: talk to the user in {ui}. Write demand artifacts' content (plans, reports, reviews, "
                f"task files) in {content}; file names stay in English."]
    return [f"- Language: write your reports in {content}; file names stay in English."]


def context_external_steps(ctx: dict | None) -> list[dict]:
    """The outside steps the context adds ([[workflows.external_steps]]): step, name, before, who, when."""
    steps = (ctx.get("workflows", {}).get("external_steps", []) if ctx else []) or []
    return [s for s in steps if isinstance(s, dict) and s.get("step")]


def check_votes(ctx: dict | None, rep: Report) -> None:
    # the vote scale was removed: the PR review only asks "Approve the PR?" (manual, yes, no)
    if ctx and ctx.get("mods", {}).get("votes"):
        rep.warn(f"context {ctx['name']}: [[mods.votes]] is no longer used (the PR review only asks "
                 "\"Approve the PR?\": manual, yes or no); delete it from context.toml")


def check_external_steps(ctx: dict | None, rep: Report) -> None:
    seen: set[str] = set()
    for s in (ctx.get("workflows", {}).get("external_steps", []) if ctx else []) or []:
        where = f"context {ctx['name']}: [[workflows.external_steps]]"
        if not isinstance(s, dict) or not EXTERNAL_STEP_RE.match(str(s.get("step", ""))):
            rep.error(f"{where} needs `step` in UPPERCASE_WITH_UNDERSCORES (current: {s!r})")
            continue
        step = s["step"]
        if step in ACTIONS or step == "UNDERSTAND" or step in seen:
            rep.error(f"{where} {step!r} repeats a step that already exists")
        if s.get("before") not in EXTERNAL_BEFORE:
            rep.error(f"{where} {step!r}: `before` must be {', '.join(EXTERNAL_BEFORE)} (current: {s.get('before')!r})")
        for key in ("name", "when"):
            if not str(s.get(key, "")).strip():
                rep.error(f"{where} {step!r} without `{key}`")
        seen.add(step)


def workflows_section(ctx: dict | None) -> str:
    rows = ["## Workflows", "",
            "Each file lists the steps of one kind of demand (`agent:` is the role; map it with the Team table).", "",
            "| Workflow | File | Use for |", "|---|---|---|"]
    for name, f in workflow_files(ctx).items():
        desc = re.search(r"^description:\s*(.+)$", f.read_text(encoding="utf-8"), re.M)
        rows.append(f"| `{name}` | `{f.as_posix()}` | {desc.group(1).strip() if desc else ''} |")
    wf = ctx.get("workflows", {}) if ctx else {}
    if wf.get("by_type"):
        rows += ["", "Card type → workflow (active context):", "",
                 *[f"- {kind} → `{name}`" for kind, name in wf["by_type"].items()]]
    if wf.get("notes"):
        rows += ["", *[f"- {n}" for n in wf["notes"]]]
    if extra := context_external_steps(ctx):
        rows += ["", "Outside steps of the active context (handled like `CODE_REVIEW`/`QA_TEST`: only the user moves a "
                 "demand into or out of them). When the plan says a demand goes through one, record it with "
                 "`demand set <id> --extra-step <STEP>` so the panel shows it:", ""]
        rows += [f"- `{s['step']}` — {s['name']}, before `{s['before']}`: {s['when']}" for s in extra]
    return "\n".join(rows)


def systems_section(ctx: dict | None, detailed: bool) -> str:
    systems = ctx.get("systems", {}) if ctx else {}
    if not systems:
        return ""
    base = kb_dir(ctx)
    intro = ("Where each system lives and how to validate it. Use these commands as given; do not "
             "search for other build tools. `<repo>` is the demand's worktree (the repo itself only when there is "
             "none). *Depends on*: when a change consumes one of these, inspect its contract (endpoints, enums, "
             "events) in that repo before planning.")
    if base:
        intro += (" *Knowledge*: the system's note in the knowledge base — what earlier demands learned "
                  "(architecture, contracts, traps, decisions). Read it before exploring or changing that system "
                  "and follow its `[[links]]` only as far as the task needs; when the code disagrees, trust the code "
                  "and report the difference. A note describes how the code **is**, legacy deviations included — a "
                  "fact, not a rule: which pattern new code follows is decided by the team's guidelines and the "
                  "policies, never by a note alone.")
    if not detailed:
        # The orchestrator only locates the system and its note: build, test and stack go in the plan's deliveries
        # (the planner and the coder get the detailed section). One line per system, to keep its prompt short.
        rows = ["## Systems", "",
                "Where each system lives (`id` is the key the agents and the knowledge base use). The build and test "
                "commands are in the agents' definitions and in each delivery of the plan; *Depends on* is the system "
                "whose contract a change must inspect.", "",
                "| System | Repos | Depends on | Knowledge |", "|---|---|---|---|"]
        for key, s in systems.items():
            note = base / KB_TYPES["sistema"] / f"{key}.md" if base else None
            rows.append(f"| {s.get('name', key)} (`{key}`) | {', '.join(f'`{r}`' for r in s.get('repos', []))} | "
                        f"{', '.join(f'`{d}`' for d in s.get('depends_on', [])) or '—'} | "
                        f"{f'`{note.as_posix()}`' if note and note.is_file() else '—'} |")
        return "\n".join(rows)
    lines = ["## Systems", "", intro, ""]
    for key, s in systems.items():
        lines.append(f"### {s.get('name', key)} (`{key}`)")
        if s.get("repos"):
            lines.append(f"- Repos: {', '.join(f'`{r}`' for r in s['repos'])}")
        note = base / KB_TYPES["sistema"] / f"{key}.md" if base else None
        if note and note.is_file():
            lines.append(f"- Knowledge: `{note.as_posix()}`")
        if s.get("stack"):
            lines.append(f"- Stack: {s['stack']}")
        if s.get("depends_on"):
            deps = ", ".join(f"`{d}`" for d in s["depends_on"])
            lines.append(f"- Depends on: {deps}")
        if s.get("build"):
            lines.append(f"- Build: `{s['build']}`")
        if s.get("test"):
            lines.append(f"- Test: `{s['test']}`")
        if detailed and s.get("notes"):
            lines += ["- Notes:", *[f"  - {n}" for n in s["notes"]]]
        lines.append("")
    return "\n".join(lines).rstrip()


def reference_section(ctx: dict | None, role: str) -> str:
    refs = ctx.get("agents", {}).get(role, {}).get("reference", []) if ctx else []
    if not refs:
        return ""
    rows = ["## Reference (read on demand)", "",
            "Not loaded up front, to keep your context small. Read a file only when its topic "
            "applies to the task.", ""]
    rows += [f"- `{(ctx['dir'] / r['path']).as_posix()}` — {r.get('when', '')}" for r in refs]
    return "\n".join(rows)


def skills_section(names: list[str], skills: dict[str, Path], provider: str,
                   preload: list[str] | None = None, ns: str = "") -> str:
    if not names:
        return ""
    preload = preload or []
    how = ("Invoke one with the `Skill` tool when the step needs it; those marked *loaded* are already "
           "in your context — do not invoke them again." if provider == "claude" else
           "Codex may list them as skills; if not, read the `SKILL.md` below and follow it.")
    rows = ["## Skills", "", f"Procedures you use in your process. {how}", ""]
    rows += [f"- `{ns}{n}` — `{(skills[n] / 'SKILL.md').as_posix()}`" + (" (*loaded*)" if n in preload else "")
             for n in names if n in skills]
    return "\n".join(rows)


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


def final_message_reminder(body: str) -> str:
    """Closing of the definition: the output JSON sits hundreds of lines before the end (policies, context) and the
    smaller model forgets the format; repeating it at the end, with the role's states, holds the last message
    (smoke test of 2026-11-04)."""
    m = re.search(r'"state":\s*"([^"]+)"', body)
    states = ", ".join(f"`{s.strip()}`" for s in m.group(1).split("|")) if m else ""
    which = f", with `state` one of {states}" if states else ", with its `state`"
    return ("# FINAL MESSAGE\n\nEnd with the JSON block of your OUTPUT and nothing else — no text before or after "
            f"it{which}. A final message without that JSON is a failed run.")


def render_agent(role: str, a: dict, cfg: dict, ctx: dict | None, tpl: Templater, servers: dict,
                 skills: dict, routing: dict, ns: str = "") -> tuple[dict, str]:
    """(frontmatter, markdown) of the agent's definition — the same for Claude and Codex."""
    source = AGENTS_DIR / role / "AGENT.md"
    meta, body = read_frontmatter(source)
    provider = cfg["provider"]["name"]
    orch = tpl.names[ORCHESTRATOR]
    sources = [source, *policy_files(ctx, role), *context_files(ctx, role)]
    cmd = "install" if ns else "apply"
    mode = systems_mode(ctx, role)
    parts = [
        f"<!-- {GENERATED_MARK} {cmd} from: {', '.join(rel(s) for s in sources)}.\n"
        f"     Do not edit: change the sources and run `python aidw.py {cmd}`. -->",
        tpl.render(body.strip(), source),
        "\n".join(["## Runtime", "",
                   f"- You are `{a['name']}` — {a['display']} (role `{role}`), a sub-agent of "
                   f"`{orch}`: one task per run, and you cannot talk to the user. Questions and approvals "
                   "go back to the orchestrator in your final JSON.",
                   f"- Model: {a['model']['name']} (`{model_tag(a['model'])}`). The orchestrator chose "
                   "the effort of this task.",
                   *(["- Max retries: 3 attempts at the same failing step (a build, a test); then stop and report "
                      "the failure `state` of your OUTPUT"] if role in ("coder", "qa") else []),
                   "- Your final message is the JSON block of your OUTPUT and nothing else: the orchestrator "
                   "only receives that; the details go in the report or the files the JSON names.",
                   *runtime_lines(cfg, ctx)]),
        skills_section(a["skills"], skills, provider, a["preload"], ns),
        mcp_agent_section(servers, role),
        systems_section(ctx, detailed=mode == "full") if mode != "none" else "",
        reference_section(ctx, role),
        "# POLICIES",
        *[tpl.include(p) for p in policy_files(ctx, role)],
    ]
    parts = [x for x in parts if x]
    if context_files(ctx, role):
        parts.append(f"# CONTEXT: {ctx['description']}")
        parts += [tpl.include(p) for p in context_files(ctx, role)]
    parts.append(final_message_reminder(body))
    description = tpl.render(meta.get("description", a["display"]), source)
    return {**meta, "description": description}, "\n\n".join(parts) + "\n"


def claude_agent_entry(role: str, meta: dict, prompt: str, ctx: dict | None, servers: dict,
                       preload: list[str] | None = None) -> dict:
    entry: dict = {"description": meta["description"], "prompt": prompt}
    if preload:
        entry["skills"] = list(preload)  # --agents accepts the same field as the frontmatter
    tools = csv_field(meta.get("tools", ""))
    if tools:
        mcp = [*mcp_for_role(servers, role), *(ctx.get("required_mcp", []) if ctx else [])]
        entry["tools"] = list(dict.fromkeys([*tools, *[f"mcp__{k}" for k in mcp]]))
    disallowed = csv_field(meta.get("disallowedTools", ""))
    ctx_agent = ctx.get("agents", {}).get(role, {}) if ctx else {}
    disallowed += [t for t in ctx_agent.get("disallowed_tools", []) if t not in disallowed]
    if disallowed:
        entry["disallowedTools"] = disallowed
    return entry


def agent_tool_policy(role: str, meta: dict, prompt: str, ctx: dict | None, servers: dict) -> dict:
    """MCPs the agent may use (None = no list: all) and blocked MCP tools. Claude enforces this through the
    subagent's `tools`/`disallowedTools` and the guard (hook of the `aidw` plugin) checks again. On Codex there is
    no per-agent MCP limit nor guard: the install there is agents and skills only (docs/claude-and-codex.md)."""
    entry = claude_agent_entry(role, meta, prompt, ctx, servers)
    mcp = sorted({t[5:].split("__")[0] for t in entry.get("tools", []) if t.startswith("mcp__")})
    return {"mcp": mcp if entry.get("tools") else None,
            "deny_tools": [t for t in entry.get("disallowedTools", []) if t.startswith("mcp__")]}


def effort_table(resolved: dict, routing: dict, cfg: dict, ns: str = "") -> str:
    """*Agents and effort*: per-delegation tier and effort matrix by complexity level, with floors (plan v4)."""
    roles = [r for r, a in resolved.items() if r != ORCHESTRATOR and a["enabled"]]
    if not roles:
        return ""
    matrix = routing_matrix(routing)
    cmd = aidw_command(bool(ns))

    def fmt(spec: dict | None) -> str:
        if not spec:
            return "—"
        return f"`{spec['tier']}` {spec['effort']}"

    rows = ["| Agent | Role | Light | Standard | Complex | Floor |", "|---|---|---|---|---|---|"]
    for r in roles:
        a = resolved[r]
        row = matrix.get(r, {})
        rows.append(f"| `{ns}{a['name']}` | `{r}` | {fmt(row.get('light'))} | {fmt(row.get('standard'))} | "
                    f"{fmt(row.get('complex'))} | {fmt(row.get('floor'))} |")
        if r == "reviewer" and "reviewer_fix" in matrix:
            frow = matrix["reviewer_fix"]
            rows.append(f"| `{ns}{a['name']}` (fix re-review) | `reviewer` | {fmt(frow.get('light'))} | "
                        f"{fmt(frow.get('standard'))} | {fmt(frow.get('complex'))} | {fmt(frow.get('floor'))} |")
    return "\n".join([
        "## Agents and effort", "",
        f"Before **every** delegation, run `{cmd} route --role <role> --demand <demand dir> [--delivery E1] "
        "[--round N]` — it computes the complexity level from the delivery's *Complexity* block, applies the local "
        "execution profile and floor, resolves the provider's newest model for the tier and saves the decision to "
        "`routes.json`.", "",
        *rows, "",
        f"Pass the `model` and `effort` returned by `route` to the base agent (`{len(roles)}` agents total; no variant copies). "
        "You may raise at most **one** level with `--raise-to <level> --reason \"<why>\"` and never go below the "
        "floor. Each agent runs **once per step**: a new round needs a named reason (the user's adjustment, a finding "
        "kept, a test that failed, a result that made no sense)."])


def variant_cells(resolved: dict) -> dict[str, list[str]]:
    """{agent name: [allowed subagent_types, without namespace]}: the 7 base agents (plan v4)."""
    return {a["name"]: [a["name"]] for r, a in resolved.items() if r != ORCHESTRATOR and a["enabled"]}


def aidw_command(global_mode: bool) -> str:
    """How to call aidw.py: relative in project mode (the chat is at the root), absolute in the plugin."""
    return f'python "{ROOT.as_posix()}/aidw.py"' if global_mode else "python aidw.py"


def explore_line(resolved: dict, fallback: str = "the built-in `Explore` subagent (read-only), "
                 "asking for `file:line` pointers") -> str:
    ex = resolved.get(EXPLORER)
    if not ex or not ex["enabled"]:
        return f"- Code exploration: {fallback}."
    return (f"- Code exploration: the `{ex['name']}` agent (*Agents and effort*), not this chat and "
            "not a generic "
            "explorer — it knows *Systems* and the policies, writes `exploration-<topic>.md` in the demand folder "
            "(the plan and the tickets reuse it) and answers numbered questions with `file:line`. Ask only what the "
            "next step needs; one exploration per topic, reused, not repeated.")


def record_hint(codex: bool, global_mode: bool = False) -> str:
    usage = ("--codex-task <task_name>" if codex else
             "--tokens <subagent_tokens> --tool-uses <tool_uses> --duration-ms <duration_ms>")
    return (f"{aidw_command(global_mode)} record --agent <name> [--effort <effort>] --label <label> "
            f"--demand <demand dir> --state <state> {usage}")


def t3_demand_steps(aidw: str) -> str:
    """T3 Code: a code demand runs in its own thread, on the worktrees T3 creates (the only ones its diff panel
    shows). Shared by the delegation section and the `go` mode."""
    return (
        "In T3 Code (host `t3-code`), a code demand (go, fix, pr-review) runs in its own T3 thread, on worktrees T3 "
        "creates (the only ones its diff panel shows). Instead of `worktree create`, run "
        f"`{aidw} worktree t3-launch --demand <id> --mode <go|fix|pr-review> --repo <main checkout>` (one `--repo` "
        "per repository; `--slug`, `--base`, `--base-for <repo folder>=<base>` and `--pr <n>` as in "
        "`worktree create`) and act on its answer: `already_here` — this thread is the demand's: "
        f"`{aidw} worktree adopt --demand <id>` (again whenever T3 adds a repository) and continue here; "
        "`existing_thread` — the demand already has its thread: give the user that link and stop here; "
        "`t3_migrate` — the demand has AiDW worktrees from before: ask the user (even when the current step "
        f"changes no code) and, on yes, run `{aidw} worktree t3-migrate --demand <id>` (it backs up the uncommitted "
        "changes and frees the branch) and launch its JSON instead; otherwise follow any `[action] T3 Code:` it prints for the context project, call "
        "`t3_thread_launch` (Claude: `mcp__t3-code__t3_thread_launch`) with its `launch` JSON (the context "
        "project's id in `projectId`), give the user the returned `link` and stop working on the demand in this "
        "chat. A repository needed later: ask the user to add it in the thread's T3 panel (\"Other "
        "repositories…\") and rerun `adopt`; if that is impossible, `worktree create` (say it will not show in the "
        "panel). Always link every `.md` you create or change by its absolute path: it opens in T3 (the demand "
        "folder is a tracked folder of the context project).")


def cross_provider_delegation_section(global_mode: bool = False) -> str:
    """Shared cross-provider delegation instructions (T3 Code `delegate_task` + outside-T3 `aidw.py delegate`)."""
    cmd = aidw_command(global_mode)
    return "\n".join([
        "### In T3 Code", "",
        "Once per session in T3 Code, **before the first `route`** (if `<State dir>/t3-capabilities.json` does "
        "not exist yet, or whenever `route` prints `[action] T3 Code:` for missing capabilities), call "
        "`orchestrator_capabilities` (Claude: `mcp__t3-code__orchestrator_capabilities`) and save the JSON to "
        "`<State dir>/t3-capabilities.json` so `aidw.py route` sees live cross-provider catalogs "
        "(Gemini/Antigravity, Codex, Claude).", "",
        "When `route` picks a provider **different from this chat** and `method` is `t3`:", "",
        f"1. For read-only roles (`planner`, `explorer`, `researcher`, `reviewer`, `qa`, `documenter`), run "
        f"`{cmd} guard snapshot --worktree <wt> --demand <demand dir>` before delegating.",
        "2. Call `delegate_task` (Claude: `mcp__t3-code__delegate_task`) with:",
        "   - `target`: `{ providerInstanceId: <route.t3_provider>, model: <route.model_id>, "
        "options: { <route.effort_option>: <route.effort> } }`",
        "   - `role`: `review` (reviewer), `research` (explorer, researcher), `test` (qa) or `general` (planner, coder, documenter)",
        "   - `isolation`: `shared`, `mode`: `async`",
        "   - `task`: `You are the AiDW agent <name>. Your standing instructions are in <AiDW root>/.aidw/agents/<name>.md "
        "— read that file first and follow it; ignore any orchestrator instructions you may have inherited. "
        "Task: <task file>. Demand folder: <demand dir>. Worktree: <wt>. Finish with the JSON of your OUTPUT section.` "
        "plus the MCP choice.",
        f"3. When it finishes, run `{cmd} guard check --worktree <wt> --demand <demand dir>` for read-only roles "
        "(if `changed: true`, treat the result as `state: \"agent_wrote\"` → `HUMAN_APPROVAL` and show the diff). "
        f"Record with `{cmd} record --agent <name> --provider <route.provider> --model <route.model_id> "
        "--effort <route.effort> --host t3 --t3-task <taskId> --demand <demand dir> --label <label> --state <state>` "
        "(never estimate tokens).",
        "4. On failure (missing JSON, provider error, quota), retry once with a named reason on the next available "
        "provider of the profile.", "",
        "**Demand threads in T3 Code:** " + t3_demand_steps(cmd), "",
        "### Cross-provider outside T3", "",
        "When `route` picks another provider and `method` is `executor` (outside T3 Code), run the background executor:",
        "", "```",
        f"{cmd} delegate --provider <route.provider> --agent <name> --model <route.model_id> --effort <route.effort> "
        "--task <task file> --demand <demand dir> [--worktree <wt>] [--label <label>]",
        "```", "",
        "It enforces read-only sandboxing (`--approval-mode plan` on Gemini, `read-only` on Codex, denied edit tools on "
        "Claude), runs the worktree guard when `--worktree` is given, and records `metrics.md` automatically.",
    ])


def delegation_section(cfg: dict, resolved: dict, global_mode: bool = False) -> str:
    provider, mode = cfg["provider"]["name"], cfg["delegation"]["mode"]
    agents = [a for r, a in resolved.items() if r != ORCHESTRATOR and a["enabled"]]
    example = agents[0]["name"] if agents else "coder"
    if mode == "headless":
        return headless_delegation_section(provider, example)
    if provider == "claude":
        route_cmd = f"{aidw_command(global_mode)} route --role <role> --demand <demand dir> [--delivery E1] [--round N]"
        lines = [
            "## How to delegate", "",
            "The agents are **native Claude Code subagents** (one per role): call them with the `Agent` tool.", "",
            f"- First, run `{route_cmd}` to resolve the model, effort and delegation method for this task (saved to "
            "`routes.json` in the demand folder).",
            "- `subagent_type`: the base agent from *Agents and effort* (e.g. `aidw:coder`).",
            "- `model` and `effort`: pass the values returned by `route` (or omit when they match the agent's default). "
            "Never pick another model on your own — only via `route` or when the user asks.",
            "- `prompt`: `Task: <task file>. Demand folder: <demand dir>.` plus the MCP "
            "choice (see *MCP tools*).",
            "- Parallel tickets: several `Agent` calls in the same message, or `run_in_background`.",
            "- After **every** subagent returns, record it — this appends `metrics.md` (with level and signals) and "
            "prints the `header` and `summary` you must show (*SHOWING RESULTS*):",
            "", "```", record_hint(codex=False, global_mode=global_mode), "```", "",
            "  `--agent` is the `subagent_type` you used; the numbers are the "
            "ones in the Agent result (`subagent_tokens`, `tool_uses`, `duration_ms`). Never estimate.",
            explore_line(resolved),
            "", cross_provider_delegation_section(global_mode),
        ]
        return "\n".join(lines)
    if global_mode:
        route_cmd = f"{aidw_command(True)} route --role <role> --demand <demand dir> [--delivery E1] [--round N]"
        return "\n".join([
            "## How to delegate", "",
            "The agents are **native Codex sub-agents** installed as roles (`~/.codex/agents/aidw-*.toml`, one per "
            "role): spawn them with `spawn_agent`.", "",
            f"- First, run `{route_cmd}` to resolve the model and reasoning effort for this task.",
            "- `agent_type`: the base role from *Agents and effort* (e.g. `aidw-coder`); pass `model` and "
            "`reasoning_effort` returned by `route` (never invent a model on your own).",
            "- `fork_turns: \"none\"` (a full-history fork rejects `agent_type`).",
            "- `task_name`: `<agent>-<label>` (e.g. `aidw-coder-t1-r1`), unique in the demand.",
            "- `message`: `Task: <task file>. Demand folder: <demand dir>. Worktree: <path>. Finish with the JSON "
            "of your OUTPUT section.` plus the MCP choice.",
            "- Sub-agents inherit your sandbox, rules and MCP servers. The writable folders are this session's folder "
            "and its `--add-dir` folders (`python aidw.py open --provider codex --demand <id>` opens the session in the "
            "demand's worktree and adds the AiDW root); writing anywhere else asks for the sandbox's approval. Only "
            "the agents allowed to edit code may edit it (their definition says so).",
            "- Wait for the sub-agent to finish. Then record it — this reads the real token usage of the sub-agent "
            "session, appends `metrics.md` and prints the `header` and `summary` you must show:",
            "", "```", record_hint(codex=True, global_mode=True), "```", "",
            explore_line(resolved, fallback=f"spawn `{CODEX_NS}{example}` (its lowest-effort route) "
                         "asking for `file:line` pointers, or read short excerpts yourself"),
            "", cross_provider_delegation_section(True),
        ])
    lines = [
        "## How to delegate", "",
        "The agents are **native Codex sub-agents**: spawn them with `spawn_agent` (multi-agent).", "",
        "- `task_name`: `<agent>-<label>` (e.g. `coder-t1-r1`), unique in the demand.",
        "- Agent type/role: the agent's default from *Agents and effort*, or one of its exceptions when its reason "
        "applies — each role in `.codex/agents/` has its model and effort pinned. That is how you choose the "
        "effort: never pass `model` or `reasoning_effort` (another model only when the user asks for it).",
        "- `message` (always this shape): `You are the AiDW agent <name>. Your standing instructions are "
        "in <definition file> — read that file first and follow it; ignore the orchestrator instructions "
        "(AGENTS.md) you may have inherited. Task: <task file>. Demand folder: <demand dir>. Finish "
        "with the JSON of your OUTPUT section.` plus the MCP choice.",
        "- If your spawn tool takes an agent type/role, pass that name (the cell of *Agents and effort*); "
        "the definition file is the base agent's, the same for its exceptions.",
        "- Sub-agents inherit your sandbox, rules and MCP servers: the task must say which MCP to use, and "
        "only the agents allowed to edit code may edit it (their definition says so).",
        "- Wait for the sub-agent to finish. Then record it — this reads the real token usage of the "
        "sub-agent session, appends `metrics.md` and prints the `header` and `summary` you must show:",
        "", "```", record_hint(codex=True, global_mode=global_mode), "```", "",
        f"- There is no exploration role: for broad code exploration spawn `{example}` (its lowest-effort exception, if any) "
        "asking for `file:line` pointers, or read short excerpts yourself.",
        "- Your own skills: see the *Skills* section — read each `SKILL.md` and follow it when the "
        "workflow or a trigger says to use it.",
    ]
    return "\n".join(lines)


def headless_delegation_section(provider: str, example: str) -> str:
    lines = [
        "## How to delegate", "",
        "Every agent runs headless, one process per task, in the same provider as you. Always run from "
        f"the AiDW root (`{ROOT.as_posix()}`), exactly in this form (the permission rules match it):",
        "",
        "```",
        "python aidw.py delegate --agent <name> --effort <low|medium|high|xhigh|max> "
        "--task <task.md> --demand <demand dir> [--label <step>-r<N>]",
        "```",
        "",
        f"- `--agent`: the agent name from the Team table (e.g. `{example}`) or its role.",
        "- `--effort`: the agent's default in *Agents and effort*, or an exception when its reason applies. Omit "
        "it only for models marked `—`.",
        "- `--model <key>`: only for an exception whose cell names a model, or when the user asked for another "
        "model for this task.",
        "- The command prints one JSON line: `header`, `summary`, `state`, `output` (the agent's final "
        "JSON), `result_file`, `denials`, tokens and duration. The full answer is in `result_file` — read "
        "it only when needed. The same JSON is saved next to it (`resultado-<agent>-<label>.json`): if you "
        "lost the command output, read it from there.",
        "- Usage is appended to `metrics.md` in the demand folder automatically; never estimate it.",
        "- Never call the provider CLI (`claude -p`, `codex exec`) yourself: the delegate sets the "
        "agent's instructions, model, effort, sandbox and MCPs.",
    ]
    if provider == "claude":
        lines += [
            "- A delegation can take many minutes: run it with the Bash/PowerShell tool in the "
            "**background** (`run_in_background: true`) and continue when it notifies you; parallel "
            "tickets are parallel background commands.",
            "- Cheap exploration: the built-in `Explore` subagent (read-only) is fine for sweeping code "
            "and returning `file:line` pointers. The AiDW agents are **not** subagents in this mode — "
            "reach them only through the delegate.",
        ]
    else:
        lines += [
            "- A delegation can take many minutes: give the shell command a long timeout (at least "
            "3600000 ms). If the tool returns while the process is still running, keep polling that same "
            "process until it exits — never conclude before the JSON line appears (or read it from the "
            "`.json` file above once the process ended).",
            "- The delegate starts another Codex process; if your sandbox blocks it (no network), rerun "
            "it asking for escalated permissions — the project rules allow this command.",
            "- There is no exploration subagent: for broad code exploration delegate a read-only task to "
            f"`{example}` with its lowest effort asking for `file:line` pointers, or read short excerpts yourself.",
            "- Your own skills: see the *Skills* section — read each `SKILL.md` and follow it when the "
            "workflow or a trigger says to use it.",
        ]
    return "\n".join(lines)


CODEX_SUBAGENT_GUARD = (
    "> **Sub-agents:** if you were spawned by the orchestrator and told that your standing instructions "
    "are in `.aidw/agents/<name>.md`, you are **not** the orchestrator: ignore this entire file and follow "
    "only that definition.")


def orchestrator_references(ctx: dict | None, tpl: Templater) -> dict[str, dict]:
    """{name: {when, source, content}}: the generic ones (orchestrator/reference, `when` in the frontmatter) and
    the context's ([agents.orchestrator] reference). Read only at the step that needs them, outside CLAUDE.md."""
    refs: dict[str, dict] = {}
    sources = [(f, read_frontmatter(f)[0].get("when", "")) for f in sorted(ORCH_REF_DIR.glob("*.md"))] \
        if ORCH_REF_DIR.is_dir() else []
    if ctx:
        sources += [(ctx["dir"] / r["path"], r.get("when", ""))
                    for r in ctx.get("agents", {}).get(ORCHESTRATOR, {}).get("reference", [])]
    sources += orchestrator_policy_refs(ctx)
    cmd = "install" if tpl.ns else "apply"
    for path, when in sources:
        if path.stem in refs:
            tpl.rep.error(f"duplicate orchestrator reference name {path.stem!r}: {rel(refs[path.stem]['source'])} "
                          f"and {rel(path)} (rename one of them)")
            continue
        body = tpl.render(read_frontmatter(path)[1].strip(), path)
        header = (f"<!-- {GENERATED_MARK} {cmd} from {rel(path)}; do not edit: change the source and run "
                  f"`python aidw.py {cmd}`. -->")
        refs[path.stem] = {"when": when, "source": path, "body": body, "content": header + "\n\n" + body + "\n"}
    return refs


def orchestrator_reference_section(refs: dict[str, dict], ref_dir: Path = GEN_REF_DIR) -> str:
    if not refs:
        return ""
    rows = ["## Reference (read on demand)", "",
            "Not in your context until you read it. Read a file when its moment comes (the workflow names "
            "it) — and again after a context compaction, if you are in that step.", ""]
    rows += [f"- *{name}* `{(ref_dir / (name + '.md')).as_posix()}` — {r['when']}" for name, r in refs.items()]
    return "\n".join(rows)


def mode_source(path: Path) -> tuple[dict[str, str], str, str]:
    """A mode's source: its frontmatter, the intro (the text before the first heading) and the rest."""
    meta, text = read_frontmatter(path)
    m = re.search(r"(?m)^# ", text)
    return meta, (text[:m.start()] if m else text).strip(), (text[m.start():] if m else "").strip()


def team_section(resolved: dict, cfg: dict, ns: str) -> str:
    provider, mode = cfg["provider"]["name"], cfg["delegation"]["mode"]
    first_col = {"headless": "Agent (`--agent`)", "native": "Agent"}[mode]
    with_definition = not (provider == "claude" and mode == "native")
    team = [f"| {first_col} | Display name | Role | Model | Default effort |"
            + (" Definition |" if with_definition else "") + " Status |",
            "|---|---|---|---|---|" + ("---|" if with_definition else "") + "---|"]
    for role, a in resolved.items():
        if role == ORCHESTRATOR:
            continue
        status = "enabled" if a["enabled"] else "disabled — do not delegate"
        eff = a["effort"] if a["model"].get("efforts") else "—"
        definition = f"`{(GEN_AGENTS_DIR / (a['name'] + '.md')).as_posix()}`" if a["enabled"] else "—"
        team.append(f"| `{ns}{a['name']}` | {a['display']} | {role} | {a['model']['name']} "
                    f"(`{model_tag(a['model'])}`) | {eff} |" + (f" {definition} |" if with_definition else "")
                    + f" {status} |")
    return "\n".join(["## Team", "", *team])


def render_orchestrator_common(resolved: dict, cfg: dict, ctx: dict | None, tpl: Templater, skills: dict,
                               refs: dict[str, dict], ns: str = "") -> str:
    """What every orchestrator mode shares, written once in the `aidw` skill (and, without a plugin, at the end of
    `orchestrator_md`): runtime, how to delegate, skills, systems, policies and the context's own text."""
    orch = resolved[ORCHESTRATOR]
    provider, mode = cfg["provider"]["name"], cfg["delegation"]["mode"]
    parts = [
        CODEX_SUBAGENT_GUARD if provider == "codex" and mode == "native" else "",
        "\n".join(["## Runtime", "",
                   f"- You are `{orch['name']}` — {orch['display']} (role `orchestrator`), the main chat.",
                   (f"- Your model: the one selected in this chat (recommended: {model_label(orch)})"
                    if provider == "claude" else f"- Your model: {model_label(orch)}"),
                   f"- Delegation mode: **{mode}**",
                   *runtime_lines(cfg, ctx, orchestrator=True),
                   *([f"- This chat may be in any folder: run the AiDW commands by absolute path "
                      f"(`{aidw_command(True)} ...`)."] if ns else [])]),
        delegation_section(cfg, resolved, global_mode=bool(ns)),
        skills_section(orch["skills"], skills, provider, ns=ns),
        systems_section(ctx, detailed=False),
        "# Policies",
        *[tpl.include(p) for p in policy_files(ctx, ORCHESTRATOR) if p not in {r["source"] for r in refs.values()}],
    ]
    parts = [x for x in parts if x]
    if context_files(ctx, ORCHESTRATOR):
        parts.append(f"# Context: {ctx['description']}")
        parts += [tpl.include(p) for p in context_files(ctx, ORCHESTRATOR)]
    return "\n\n".join(parts) + "\n"


def render_mode(mode: str, resolved: dict, cfg: dict, ctx: dict | None, tpl: Templater, servers: dict,
                routing: dict, refs: dict[str, dict] | None = None, ns: str = "", ref_dir: Path = GEN_REF_DIR) -> str:
    """The instructions of one orchestrator mode with a source (`go`, `survey` and the lean ones), without its intro:
    the mode's text, its team, efforts, MCPs and references. A lean mode (`roles` in the frontmatter) sees only the
    roles it delegates to, no workflows, its references inline (survey: the procedure and the estimation scale) and
    nothing else to read on demand but the policies."""
    path = MODE_SOURCES[mode]
    meta, _, body = mode_source(path)
    refs = refs or {}
    roles = csv_field(meta.get("roles", ""))
    if roles:
        resolved = {r: a for r, a in resolved.items() if r == ORCHESTRATOR or r in roles}
        servers = {k: v for k, v in servers.items() if not v.get("agents") or any(r in v["agents"] for r in roles)}
        policies = set(policy_files(ctx))
        inline = [refs[n]["body"] for n in csv_field(meta.get("inline", "")) if n in refs]
        listed = {n: r for n, r in refs.items() if r["source"] in policies}
    else:
        inline, listed = [], refs
    cmd = "install" if ns else "apply"
    parts = [
        f"<!-- {GENERATED_MARK} {cmd} — mode {mode}; do not edit. Sources: orchestrator/{path.name}, "
        f"orchestrator/policies/ and the active context; run `python aidw.py {cmd}` after changing them. -->",
        f"<!-- source: {rel(path)} -->\n\n" + tpl.render(body, path).replace(
            "{{routing_rules}}", routing_rules_table(routing, ctx)),
        *inline,
        team_section(resolved, cfg, ns),
        effort_table(resolved, routing, cfg, ns),
        "" if roles else workflows_section(ctx),
        mcp_orchestrator_section(servers, resolved),
        orchestrator_reference_section(listed, ref_dir),
    ]
    return "\n\n".join(x for x in parts if x) + "\n"


def render_claude_subagent(role: str, a: dict, meta: dict, prompt: str, effort: str, name: str,
                           ctx: dict | None, servers: dict, model: dict | None = None, ns: str = "",
                           guard: str = "") -> str:
    model = model or a["model"]
    entry = claude_agent_entry(role, meta, prompt, ctx, servers)
    description = meta["description"]
    # Variants: one-line description. The orchestrator picks them from the Agents and effort table, and the list
    # of agents with their descriptions goes into every session (the full description stays only on the base agent).
    if model["key"] != a["model"]["key"]:
        description = (f"{a['display']} with {model['name']}, effort {effort or '—'}: same role as "
                       f"{ns}{a['name']}. Only for the exception in the Agents and effort table.")
        prompt = prompt.replace(f"- Model: {a['model']['name']} (`{model_tag(a['model'])}`).",
                                f"- Model: {model['name']} (`{model_tag(model)}`).")
    elif name != a["name"]:
        description = (f"{a['display']}, effort {effort}: same role as {ns}{a['name']}. "
                       "Only for the exception in the Agents and effort table.")
    if guard:
        description = f"{guard} {description}"
    front = ["---", f"name: {name}", f"description: {json.dumps(description, ensure_ascii=False)}",
             f"model: {model.get('alias') or model['model_id']}"]
    if effort:
        front.append(f"effort: {effort}")
    front.append("omitClaudeMd: true")
    if a["preload"]:
        front += ["skills:", *[f"  - {ns}{x}" for x in a["preload"]]]
    if entry.get("tools"):
        front.append("tools: " + ", ".join(entry["tools"]))
    if entry.get("disallowedTools"):
        front.append("disallowedTools: " + ", ".join(entry["disallowedTools"]))
    reserved = {"name", "description", "model", "effort", "skills", "omitClaudeMd", "tools", "disallowedTools"}
    front += [f"{k}: {v}" for k, v in meta.items() if k not in reserved]
    front.append("---")
    return "\n".join(front) + "\n\n" + prompt


def render_codex_role(a: dict, meta: dict, prompt: str, name: str = "", model: dict | None = None,
                      effort: str | None = None, ns: str = "") -> str:
    """Native Codex role (.codex/agents/<name>.toml), with the model and effort pinned. One per variant (the
    default and each exception of [effort.variants], like Claude's subagents): the orchestrator spawns the role by
    name and never passes `model`/`reasoning_effort`."""
    name = name or a["name"]
    model = model or a["model"]
    effort = a["effort"] if effort is None else effort
    description = meta["description"]
    if name != a["name"]:
        guard = f"{PLUGIN_GUARD} " if description.startswith(PLUGIN_GUARD) else ""
        description = (f"{guard}{a['display']} with {model['name']}, effort {effort or '—'}: same role as "
                       f"{ns}{a['name']}. Only for the exception in the Agents and effort table.")
    lines = [f"# {GENERATED_MARK} apply — do not edit; change the sources and run `python aidw.py apply`.",
             f"name = {toml_value(ns + name)}",
             f"description = {toml_value(description)}",
             f"model = {toml_value(model['model_id'])}"]
    if effort:
        lines.append(f"model_reasoning_effort = {toml_value(effort)}")
    lines.append("developer_instructions = " + toml_value(prompt))
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Permission rules
# ---------------------------------------------------------------------------

def expand_git_ask(subcommands: list[str]) -> list[str]:
    """`commit` → ask for `git commit ...` and `git -C <folder> commit ...`, in Bash and PowerShell."""
    rules = []
    for tool in ("Bash", "PowerShell"):
        for sub in subcommands:
            rules += [f"{tool}(git {sub})", f"{tool}(git {sub} *)", f"{tool}(git -C * {sub})",
                      f"{tool}(git -C * {sub} *)"]
    return rules


# ---------------------------------------------------------------------------
# Writing and syncing
# ---------------------------------------------------------------------------

def write_if_changed(path: Path, content: str, dry: bool, rep: Report) -> None:
    old = path.read_text(encoding="utf-8") if path.exists() else None
    if old == content:
        return
    if dry:
        rep.info(f"(dry-run) {'create' if old is None else 'update'} {rel(path)}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")
    rep.ok(f"{'created' if old is None else 'updated'} {rel(path)}")


def remove_generated(path: Path, dry: bool, rep: Report, why: str) -> None:
    if not path.exists():
        return
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return
    if not is_generated(text) and '"generated_by": "aidw.py' not in text:
        return
    if dry:
        rep.info(f"(dry-run) remove {rel(path)}")
    else:
        path.unlink()
        rep.ok(f"removed {rel(path)} ({why})")


def is_link(p: Path) -> bool:
    return p.is_symlink() or (hasattr(os.path, "isjunction") and os.path.isjunction(p))


def make_link(link: Path, target: Path) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    if not IS_WINDOWS:
        os.symlink(target, link, target_is_directory=True)
        return
    try:  # junction: needs neither admin nor developer mode on Windows
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    except (ImportError, AttributeError, OSError):
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)


def remove_link(p: Path) -> None:
    if IS_WINDOWS:
        os.rmdir(p)
    else:
        p.unlink()


def sync_skill_links(folder: Path, desired: dict[str, Path], dry: bool, rep: Report) -> None:
    desired = dict(desired)
    if folder.is_dir():
        for entry in folder.iterdir():
            if not is_link(entry):
                if entry.name in desired:
                    rep.warn(f"{rel(entry)} is a real directory; it will not be replaced by a link")
                    desired.pop(entry.name)
                continue
            target = desired.get(entry.name)
            if target and Path(os.path.realpath(entry)) == target.resolve():
                desired.pop(entry.name)
                continue
            if dry:
                rep.info(f"(dry-run) remove link {rel(entry)}")
            else:
                remove_link(entry)
                rep.ok(f"removed link {rel(entry)}")
    for name, target in desired.items():
        if dry:
            rep.info(f"(dry-run) link {rel(folder / name)} -> {rel(target)}")
        else:
            make_link(folder / name, target)
            rep.ok(f"linked {rel(folder / name)} -> {rel(target)}")


def merge_list(existing: list, previously_managed: list, managed: list) -> list:
    kept = [x for x in existing if x not in previously_managed]
    return kept + [x for x in managed if x not in kept]


def sync_claude_settings(managed: dict, previous: dict, dry: bool, rep: Report) -> None:
    """Updates only the keys apply manages; the rest of the file is preserved."""
    try:
        data = json.loads(CLAUDE_SETTINGS.read_text(encoding="utf-8")) if CLAUDE_SETTINGS.exists() else {}
    except json.JSONDecodeError:
        rep.error(f"{rel(CLAUDE_SETTINGS)} is not valid JSON; fix or delete the file")
        return
    # the orchestrator's model and effort are the chat's: AiDW no longer pins them, and removes only what it wrote
    for key in ("model", "effortLevel"):
        if previous.get(key) and data.get(key) == previous[key]:
            data.pop(key)
    perms = data.setdefault("permissions", {})
    for key in ("allow", "ask", "deny", "additionalDirectories"):
        merged = merge_list(perms.get(key, []), previous.get(key, []), managed[key])
        if merged:
            perms[key] = merged
        else:
            perms.pop(key, None)
    if not perms:
        data.pop("permissions")
    approved = merge_list(data.get("enabledMcpjsonServers", []), previous.get("enabledMcpjsonServers", []),
                          managed["enabledMcpjsonServers"])
    if approved:
        data["enabledMcpjsonServers"] = approved
    else:
        data.pop("enabledMcpjsonServers", None)
    env = data.setdefault("env", {})
    for k, v in previous.get("env", {}).items():
        if k not in managed["env"] and env.get(k) == v:
            env.pop(k)
    env.update(managed["env"])
    if not env:
        data.pop("env")
    write_if_changed(CLAUDE_SETTINGS, json.dumps(data, indent=2, ensure_ascii=False) + "\n", dry, rep)


def remove_mcp_json_entries(previous: list, dry: bool, rep: Report) -> None:
    """Removes from the root .mcp.json the servers the old project mode put there (the user's own stay)."""
    try:
        data = json.loads(MCP_JSON.read_text(encoding="utf-8")) if MCP_JSON.exists() else {}
    except json.JSONDecodeError:
        rep.warn(f"{rel(MCP_JSON)} is not valid JSON; remove the AiDW servers by hand, if any")
        return
    entries = data.setdefault("mcpServers", {})
    for key in previous:
        entries.pop(key, None)
    write_if_changed(MCP_JSON, json.dumps(data, indent=2, ensure_ascii=False) + "\n", dry, rep)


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


def sync_generated_dir(folder: Path, files: dict[str, str], ext: str, dry: bool, rep: Report) -> None:
    """Writes {name: content} to folder/<name><ext> and removes leftover generated files."""
    for name, content in files.items():
        write_if_changed(folder / f"{name}{ext}", content, dry, rep)
    if folder.is_dir():
        for f in folder.glob(f"*{ext}"):
            if f.stem not in files:
                remove_generated(f, dry, rep, "no longer part of the config")


def previous_runtime() -> dict:
    try:
        return json.loads(RUNTIME_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def workflow_files(ctx: dict | None) -> dict[str, Path]:
    """Available workflows: the core ones and those in contexts/<name>/workflows/, which replace same-named ones."""
    files = {f.stem: f for f in sorted(WORKFLOWS_DIR.glob("*.yaml"))}
    if ctx and (ctx["dir"] / "workflows").is_dir():
        files.update({f.stem: f for f in sorted((ctx["dir"] / "workflows").glob("*.yaml"))})
    return dict(sorted(files.items()))


def check_workflows(resolved: dict, skills: dict, ctx: dict | None, rep: Report) -> None:
    files = workflow_files(ctx)
    check_external_steps(ctx, rep)
    check_votes(ctx, rep)
    for kind, name in (ctx.get("workflows", {}).get("by_type", {}) if ctx else {}).items():
        if name not in files:
            rep.error(f"context {ctx['name']}: [workflows.by_type] {kind!r} points to the missing workflow {name!r}")
    for wf in files.values():
        text = wf.read_text(encoding="utf-8")
        for agent in sorted(set(re.findall(r"^\s*agent:\s*([\w-]+)", text, re.M))):
            if agent not in resolved:
                rep.warn(f"{rel(wf)}: unknown agent {agent!r}")
        for skill in sorted(set(re.findall(r"^\s*skill:\s*([\w-]+)", text, re.M))):
            if skill not in skills:
                rep.warn(f"{rel(wf)}: unknown skill {skill!r}")


def build(cfg: dict, catalog: dict, rep: Report, ns: str = "", ref_dir: Path = GEN_REF_DIR) -> dict | None:
    """Validates and renders everything in memory (nothing is written)."""
    ctx = load_context(cfg, rep)
    skills = available_skills(ctx, rep)
    resolved = resolve(cfg, catalog, ctx, skills, rep)
    routing = load_routing(rep, ctx)
    check_execution(cfg, rep)
    if not resolved:
        return None
    attach_variants(resolved, routing, catalog, rep)
    check_workflows(resolved, skills, ctx, rep)
    servers = resolve_mcp(cfg, rep)
    if rep.errors:
        return None
    tpl = Templater(resolved, ctx, rep, ns)
    agents = {}
    for role, a in resolved.items():
        if role != ORCHESTRATOR and a["enabled"]:
            meta, prompt = render_agent(role, a, cfg, ctx, tpl, servers, skills, routing, ns)
            agents[role] = {"meta": meta, "prompt": prompt}
    refs = orchestrator_references(ctx, tpl)
    common_md = render_orchestrator_common(resolved, cfg, ctx, tpl, skills, refs, ns)
    modes = {}
    for m, path in MODE_SOURCES.items():
        if path is not None:
            meta, intro, _ = mode_source(path)
            modes[m] = {**meta, "intro": tpl.render(intro, path),
                        "md": "" if meta.get("base") else
                        render_mode(m, resolved, cfg, ctx, tpl, servers, routing, refs, ns, ref_dir)}
    if rep.errors:
        return None
    # `orchestrator_md`: all that `go` gets (its mode and the shared part), in one text
    return {"ctx": ctx, "skills": skills, "resolved": resolved, "routing": routing, "servers": servers,
            "agents": agents, "common_md": common_md, "modes": modes,
            "orchestrator_md": modes["go"]["md"] + "\n" + common_md, "orchestrator_refs": refs}


def write_runtime(cfg: dict, b: dict, dry: bool, rep: Report) -> None:
    """The run-time state under .aidw/ (no chat environment): runtime.json (read by the guard and the mods), each
    agent's definition in .aidw/agents/ (the headless executor, `aidw.py delegate`) and, on Claude,
    .aidw/claude-agents.json (`claude -p --agents`). Also creates the state folder."""
    ctx, resolved, servers = b["ctx"], b["resolved"], b["servers"]
    provider, mode = cfg["provider"]["name"], cfg["delegation"]["mode"]
    sdir = state_dir(ctx)
    if not sdir.is_dir():
        if dry:
            rep.info(f"(dry-run) create {rel(sdir)}/")
        else:
            sdir.mkdir(parents=True)
            rep.ok(f"created {rel(sdir)}/")
    files = {resolved[role]["name"]: g["prompt"] for role, g in b["agents"].items()}
    sync_generated_dir(GEN_AGENTS_DIR, files, ".md", dry, rep)
    if provider == "claude":
        agents_json = {resolved[r]["name"]: claude_agent_entry(r, g["meta"], g["prompt"], ctx, servers,
                                                               resolved[r]["preload"])
                       for r, g in b["agents"].items()}
        write_if_changed(CLAUDE_AGENTS_JSON, json.dumps(agents_json, indent=2, ensure_ascii=False) + "\n", dry, rep)
    else:
        remove_generated(CLAUDE_AGENTS_JSON, dry, rep, "codex provider")
    runtime = {
        "generated_by": "aidw.py apply",
        "root": ROOT.as_posix(),
        "provider": provider,
        "delegation": mode,
        "context": ctx["name"] if ctx else None,
        "state_dir": sdir.as_posix(),
        "agents": {role: {"name": a["name"], "display": a["display"], "enabled": a["enabled"],
                          "model": a["model"]["key"], "model_id": a["model"]["model_id"],
                          "effort": a["effort"], "skills": a["skills"], "preload": a["preload"],
                          **({"tools": agent_tool_policy(role, b["agents"][role]["meta"], b["agents"][role]["prompt"],
                                                         ctx, servers)} if role in b["agents"] else {})}
                   for role, a in resolved.items()},
        "mcp": list(servers),
        "variants": variant_cells(resolved),
        "route_mode": True,
        "execution": {"profile": cfg["execution"]["profile"], "providers": execution_providers(cfg)},
        "routing_matrix": routing_matrix(b["routing"]),
        "external_steps": [{k: s.get(k, "") for k in ("step", "name", "before", "who")}
                           for s in context_external_steps(ctx)],
    }
    write_if_changed(RUNTIME_FILE, json.dumps(runtime, indent=2, ensure_ascii=False) + "\n", dry, rep)


def remove_project_mode(prev: dict, dry: bool, rep: Report) -> None:
    """Removes what the old project mode generated at the AiDW root (plan v4, C1): CLAUDE.md, AGENTS.md, the
    subagents and skill links of .claude/ and .codex/.agents, the Codex project config and rules, the rendered
    references, and AiDW's own entries in .claude/settings.local.json and .mcp.json. Only files AiDW marked as
    generated, and only the keys it recorded as its own: whatever the user wrote stays."""
    for path in (CLAUDE_MD, AGENTS_MD, CODEX_CONFIG, CODEX_RULES):
        remove_generated(path, dry, rep, "project mode removed: the product is the installed plugin")
    for folder, ext in ((CLAUDE_SUBAGENTS, ".md"), (CODEX_SUBAGENTS, ".toml")):
        sync_generated_dir(folder, {}, ext, dry, rep)
    for folder in (CLAUDE_SKILLS, CODEX_SKILLS):
        if folder.is_dir():
            sync_skill_links(folder, {}, dry, rep)
    if GEN_REF_DIR.is_dir():  # the rendered references carry no mark: the folder is AiDW's own
        for f in GEN_REF_DIR.glob("*.md"):
            if dry:
                rep.info(f"(dry-run) remove {rel(f)}")
            else:
                f.unlink()
                rep.ok(f"removed {rel(f)} (project mode removed)")
    managed = prev.get("claude_settings") or {}
    if managed and CLAUDE_SETTINGS.exists():
        sync_claude_settings({"allow": [], "ask": [], "deny": [], "additionalDirectories": [],
                              "enabledMcpjsonServers": [], "env": {}}, managed, dry, rep)
    if managed.get("enabledMcpjsonServers") and MCP_JSON.exists():
        remove_mcp_json_entries(managed["enabledMcpjsonServers"], dry, rep)
    if dry:
        return
    for path, empty in ((CLAUDE_SETTINGS, {}), (MCP_JSON, {"mcpServers": {}})):
        try:
            if path.is_file() and json.loads(path.read_text(encoding="utf-8")) == empty:
                path.unlink()
                rep.ok(f"removed {rel(path)} (nothing of the user's left in it)")
        except (OSError, json.JSONDecodeError):
            pass
    for folder in (CLAUDE_SUBAGENTS, CLAUDE_SKILLS, CODEX_SUBAGENTS, CODEX_RULES.parent, CODEX_CONFIG.parent,
                   CODEX_SKILLS, CODEX_SKILLS.parent, GEN_REF_DIR):
        if folder.is_dir() and not is_link(folder) and not any(folder.iterdir()):
            folder.rmdir()


def sync_runtime(cfg: dict, catalog: dict, dry: bool, rep: Report) -> bool:
    """Validates the configuration and writes the run-time state (write_runtime); also cleans up the old project
    mode and records the active context in state/config.json when an older config still held it."""
    for hint in config_hints(catalog):
        rep.info(f"config: {hint}")
    prev = previous_runtime()
    b = build(cfg, catalog, rep)
    if b is None:
        return False
    ctx = b["ctx"]
    rep.ok(f"valid configuration · provider {cfg['provider']['name']} · delegation {cfg['delegation']['mode']} · "
           f"profile {cfg['execution']['profile']}" + (f" · context {ctx['name']}" if ctx else ""))
    write_runtime(cfg, b, dry, rep)
    remove_project_mode(prev, dry, rep)
    if state_active_context() is None:
        if dry:
            rep.info(f"(dry-run) record the active context ({cfg['context']['active'] or 'none'}) in "
                     f"{rel(CONFIG_STATE_FILE)}")
        else:
            save_config_state(cfg)
            rep.ok(f"active context ({cfg['context']['active'] or 'none'}) recorded in {rel(CONFIG_STATE_FILE)}")
    return True


def apply(cfg: dict, catalog: dict, dry: bool, next_hint: bool = True) -> bool:
    """Validates aidw.config.toml, the context and every prompt, and writes only the run-time state under .aidw/
    (sync_runtime). It no longer generates a chat environment at the root: the product is the plugin (`install`)
    and the Codex global install (`install --provider codex`)."""
    heading("Validating configuration" + (" (dry-run)" if dry else ""))
    rep = Report()
    if not sync_runtime(cfg, catalog, dry, rep):
        print("\nFix the errors above and run again.")
        return False
    print(f"\nDone{' (nothing was changed: dry-run)' if dry else ''}"
          f"{f' with {len(rep.warnings)} warning(s)' if rep.warnings else ''}."
          + (" Next: `python aidw.py install` (and `--provider codex` for Codex), then a new chat." if next_hint else ""))
    return True


# ---------------------------------------------------------------------------
# Global install in Claude: plugin per context (aidw.py install / uninstall)
# ---------------------------------------------------------------------------

def plugin_name(ctx: dict | None = None) -> str:
    """Always `aidw`: commands and agents have the same name on any machine and context (the active context changes
    the plugin's content — rules, systems, policies —, not its name)."""
    return "aidw"


def sha(content: bytes) -> str:
    import hashlib
    return hashlib.sha256(content).hexdigest()


def is_admin_skill(path: Path) -> bool:
    return read_frontmatter(path)[0].get("aidw") == "admin"


def shipped_skills(b: dict) -> dict[str, Path]:
    """The skills the install ships: the orchestrator's, the enabled agents' and the `aidw: admin` ones."""
    resolved = b["resolved"]
    used = set(resolved[ORCHESTRATOR]["skills"]) | {n for a in resolved.values() if a["enabled"] for n in a["skills"]}
    used |= {n for n, d in b["skills"].items() if is_admin_skill(d / "SKILL.md")}
    return {n: b["skills"][n] for n in sorted(used & set(b["skills"]))}


def skill_modes(skills: dict[str, Path]) -> dict[str, dict]:
    """The skills that are modes of `/aidw`: the ones a user calls (`aidw: admin`, like `knowledge` and `context`, or
    a context's with `user-invocable: true`), except the commands of their own (`disable-model-invocation: true`,
    like `done`: the model cannot call them). {name: {summary, args}}, by name."""
    modes = {}
    for name, d in sorted(skills.items()):
        meta = read_frontmatter(d / "SKILL.md")[0]
        if (meta.get("aidw") == "admin" or meta.get("user-invocable") == "true") and \
                meta.get("disable-model-invocation") != "true" and name not in MODE_SOURCES:
            description = meta.get("description", "").strip().strip("\"'")
            modes[name] = {"summary": re.split(r"(?<=\.)\s| — ", description, maxsplit=1)[0],
                           "args": meta.get("argument-hint", "").strip().strip("\"'")}
    return modes


def guard_skill(text: str) -> str:
    """Puts the AiDW notice at the start of the SKILL.md description, removes the `aidw:` mark from the frontmatter
    and resolves `{{root}}` (the skill runs in any folder and calls aidw.py by absolute path). Only a skill with
    `disable-model-invocation: true` (`done`) stays in the `/` menu: the user's single entry is `/aidw`, which calls
    the other skills a user may want (`aidw: admin`, a context's `user-invocable: true`) as its modes; the rest are
    tools for the agents and the orchestrator. The others get `user-invocable: false` (the model still calls them
    through the Skill tool)."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return text
    end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), len(lines))
    front = lines[1:end]
    admin = any(line.strip() == "aidw: admin" for line in front)
    command = any(line.strip() == "disable-model-invocation: true" for line in front)
    guard = ADMIN_GUARD if admin else PLUGIN_GUARD
    for i, line in enumerate(front):
        if line.startswith("description:"):
            value = line[len("description:"):].strip()
            if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
                try:
                    value = json.loads(value)
                except ValueError:
                    value = value[1:-1]
            elif len(value) >= 2 and value[0] == "'" and value[-1] == "'":
                value = value[1:-1].replace("''", "'")
            front[i] = f"description: {json.dumps(f'{guard} {value}', ensure_ascii=False)}"
    front = [line for line in front if not line.startswith(("aidw:", "user-invocable:"))]
    if not command:
        front.append("user-invocable: false")
    return "\n".join([lines[0], *front, *lines[end:]]).replace("{{root}}", ROOT.as_posix())


def entry_commands(plugin: str, codex: bool) -> dict[str, str]:
    """How the user calls AiDW in the chat: the entry and the two commands of their own."""
    return ({"aidw": "$aidw", "done": "$aidw-done", "list": "$aidw-list"} if codex else
            {"aidw": f"/{plugin}", "done": f"/{plugin}:done", "list": f"/{plugin}:list"})


def codex_commands(text: str) -> str:
    """The Claude command names of the sources (`/aidw go`, `/aidw:done`) in Codex's form (`$aidw go`)."""
    return re.sub(r"/aidw:(done|list)\b", r"$aidw-\1", re.sub(r"(?<![\w/])/aidw(?=[\s`])", "$aidw", text))


def mode_rows(b: dict, cmd: str, codex: bool = False) -> list[tuple[str, str, str]]:
    """(mode, usage, summary) of every mode, in the router's order: AiDW's, then the skills'."""
    rows = []
    for m in MODE_SOURCES:
        if codex and m == "diff":  # Claude only
            continue
        args, summary = (GENERATED_MODES[m] if m in GENERATED_MODES else
                         (b["modes"][m].get("args", ""), b["modes"][m].get("summary", "")))
        rows.append((m, f"{cmd} {m} {args}".strip(), summary))
    for name, s in skill_modes(shipped_skills(b)).items():
        rows.append((name, f"{cmd} {name} {s['args']}".strip(), s["summary"]))
    return rows


def suggest_mode(text: str, modes: tuple[str, ...] | list[str] = ()) -> tuple[str, bool]:
    """The router of `/aidw <text>`, as the `aidw` skill describes it: (mode, direct). `direct` when the first word
    is a mode (the request is the rest) or the text is empty (`go` resumes); otherwise the suggestion the router
    asks the user to confirm. `modes`: every mode of this install (default: AiDW's own)."""
    modes = list(modes or MODE_SOURCES)
    words = text.split(maxsplit=1)
    if not words:
        return "go", True
    if words[0].lower() in modes:
        return words[0].lower(), True
    low = text.lower()
    for name in modes:  # a skill mode named in the text (e.g. a context's)
        if name not in MODE_SOURCES and re.search(rf"\b{re.escape(name)}\b", low):
            return name, False
    for mode, pattern, _ in ROUTER_RULES:
        if mode in modes and re.search(pattern, low):
            return mode, False
    return "go", False


def aidw_skill(plugin: str, b: dict, skill_dir: Path, provider: str = "claude") -> str:
    """The single entry `/aidw <text>` (Codex: `$aidw`): the router, then the orchestrator's shared instructions."""
    codex = provider == "codex"
    c = entry_commands(plugin, codex)
    aidw = aidw_command(True)
    rows = mode_rows(b, c["aidw"], codex)
    skills = [m for m, *_ in rows if m not in MODE_SOURCES]
    description = (f"{PLUGIN_GUARD} The AiDW entry: `{c['aidw']} <mode> <request>` starts that mode (go, fix, "
                   "survey, pr-review, ask, investigate, card, refine, explain…); `" + c["aidw"] + " <text>` "
                   "suggests the mode and asks.")
    rules = [f"   {i}. {why} → `{mode}`" for i, (mode, _, why) in enumerate(ROUTER_RULES, 2)
             if mode in MODE_SOURCES or mode in skills]
    ask = ("a question in the chat with numbered options" if codex else
           "AskUserQuestion (if it is deferred, load it with ToolSearch `select:AskUserQuestion`)")
    skill_call = (f"read `{CODEX_SKILLS_HOME.as_posix()}/{CODEX_NS}<name>/SKILL.md` and follow it, with the request"
                  if codex else f"call the skill `{plugin}:<name>` with the Skill tool, the request as its `args`")
    bind = ("" if codex else
            f"`{aidw} session bind --mode <mode> --request \"<the request, up to 200 characters, without quotes>\"`, "
            "which turns on orchestrator mode in this session; then ")
    text = "\n".join([
        "---", "name: aidw", f"description: {json.dumps(description, ensure_ascii=False)}",
        *([] if codex else ['argument-hint: "[mode] <request>"', "disable-model-invocation: true"]), "---", "",
        f"<!-- {GENERATED_MARK} install; do not edit: change the sources and run `python aidw.py install`. -->", "",
        "# AiDW", "",
        "User request (may be empty): " + ("the text of the message that called this skill, after `$aidw`."
                                           if codex else "$ARGUMENTS"), "",
        "## 1. Choose the mode", "",
        "| Mode | Call | What it does |", "|---|---|---|",
        *["| `{}` | `{}` | {} |".format(m, usage.replace("|", "\\|"), summary.replace("|", "\\|"))
          for m, usage, summary in rows], "",
        "- **The first word is a mode** of the table (any case): go straight to it; the request is the rest.",
        "- **No request:** `go` (it resumes the demand of this folder or session, or asks which).",
        "- **Otherwise,** suggest the mode by the first of these that matches the request:",
        "   1. the name of a mode of the table that is not AiDW's own (a context's, e.g.) → that mode",
        *rules,
        f"   {len(rules) + 2}. anything else (a task to implement) → `go`",
        f"  Then ask the user with {ask}: the suggestion first (recommended), then the two next most likely modes, "
        "each with a short line from the table; the user may name another mode. The request stays the whole text. "
        "Do not start anything before the answer.", "",
        "## 2. Start the mode", "",
        f"- **Orchestrator modes** (the ones with a file): {bind}read the mode's file, "
        f"`{(skill_dir / 'modes').as_posix()}/<mode>.md`, and follow it with the request. "
        f"`pr-review` is `go` with the request `pr <request>`{'' if codex else ' (`--mode go`)'}.",
        ("- **`exit`:** read its file the same way and follow it; it does not enter orchestrator mode." if codex else
         "- **`exit` and `diff`:** read the file the same way and follow it; they do not enter orchestrator mode."),
        f"- **Skill modes** ({', '.join(f'`{s}`' for s in skills) or 'none in this install'}): {skill_call}. "
        "No orchestrator mode.",
        f"- `{c['list']}` and `{c['done']}` are commands of their own, not modes.", "",
        "The sections below are the shared instructions of the orchestrator modes; they do not apply to `exit`, "
        + ("" if codex else "`diff`, ") + "a skill mode or the commands of their own.", "",
        b["common_md"].strip(), "",
    ])
    return codex_commands(text) if codex else text


def mode_file(mode: str, plugin: str, b: dict, skill_dir: Path, provider: str = "claude",
              language: str = DEFAULT_LANGUAGE) -> str:
    """`modes/<mode>.md` of the `aidw` skill: what the mode adds to the shared instructions."""
    codex = provider == "codex"
    c = entry_commands(plugin, codex)
    aidw = aidw_command(True)
    path = skill_dir / "modes" / f"{mode}.md"
    head = f"<!-- {GENERATED_MARK} install; do not edit: change the sources and run `python aidw.py install`. -->"
    if mode == "exit":
        text = "\n".join([
            head, "", "# Leave orchestrator mode", "",
            "Leave AiDW orchestrator mode. If a demand is open in this session, record where it stopped: "
            f"`{aidw} demand set <id> --status paused --note \"<next step>\"` and, if it helps, a short `state.md` "
            "in its folder. "
            + ("" if codex else f"Finally, `{aidw} session unbind`, which takes the session out of the mode (in the "
               "terminal, the hook does not receive the slash command). ")
            + f"Then answer normally, without the orchestrator rules, until `{c['aidw']}` is called again "
            f"(`{c['aidw']} go` resumes from the recorded step). Answer the user in {language_label(language)}.", ""])
        return codex_commands(text) if codex else text
    if mode == "diff":
        return diff_mode(plugin, language)
    m = b["modes"][mode]
    lean = bool(m.get("roles"))
    survey = mode == "survey"
    skill_md = (skill_dir / "SKILL.md").as_posix()
    request = "The request is the text the router gave this mode (may be empty)."
    lines = [
        head, "", f"# {m['title']}", "",
        f"From this message on you are the AiDW orchestrator in this session, until the user calls "
        f"`{c['aidw']} exit`, closes the task with `{c['done']}` or asks to stop. {request}", "",
        *([m["intro"], ""] if m["intro"] else []),
    ]
    if m.get("base"):
        base = skill_dir / "modes" / f"{m['base']}.md"
        lines += [
            f"Now read `{base.as_posix()}` and follow it with this request: its steps and everything after them; the "
            "text above replaces what it says otherwise.", "",
            f"After a conversation compaction, reread `{skill_md}`, this file (`{path.as_posix()}`) and "
            f"`{base.as_posix()}` before continuing.", ""]
        return codex_commands("\n".join(lines)) if codex else "\n".join(lines)
    workspace = "" if lean else (
        "6. **Code:** the demand's worktree (section *Workspace*). Codex has no "
        "`EnterWorktree`: every task takes the worktree's absolute path. `worktree create` writes to the "
        "repository's `.git`, which the Codex sandbox leaves read-only: ask for approval (escalation) for "
        "that command and for any write outside the session folder (in Codex, AiDW installs no profile or "
        "rules). " + t3_demand_steps(aidw) + " Outside T3 Code, after "
        f"creating the worktree, ask the user to reopen with `{aidw} open --provider codex --demand <id>`." if codex else
        "6. **Code:** the demand's worktree (section *Workspace*); all of them live in the demand folder "
        "(`<worktree root>/<id>/<repository>`). " + t3_demand_steps(aidw) + " "
        "Outside T3 Code, if the session opened in that folder or in one of its "
        "worktrees (`demand` in `project detect`, e.g. `aidw open --demand`), stay where you are; "
        "in the desktop app, `mcp__ccd_directory__change_directory` to the worktree (one repository) or the "
        "demand folder (more than one); with no worktree (read-only, or repositories used in place, as in an "
        "imported demand), to the demand's state folder (`<State dir>/<id>`, which every demand has); in the "
        "terminal, `EnterWorktree` with the demand id. In the app, after moving (or when staying), "
        "add the Runtime *Session folders* with `mcp__ccd_directory__request_directory`, once per "
        "session, so plans and reports open in the app. The diff panel shows one repository "
        f"at a time: `{c['aidw']} diff` switches to the next, `{c['aidw']} diff <repo>` goes to one and "
        f"`{c['aidw']} diff exit` returns to the demand folder.")
    lines += [
        f"After a conversation compaction, reread `{skill_md}` and this file (`{path.as_posix()}`) before "
        "continuing.", "",
        "## When called: open or resume the demand", "",
        f"1. Run `{aidw} project detect --json` (current folder) and `{aidw} demand list --active --json`"
        + ("." if codex else
           ". Once the demand is chosen, `session bind --demand <id>` (`demand set` already binds the demand it "
           "writes)."),
        ("2. **Which demand:** the id this call gives (above). An active demand of this mode that matches the "
         "request (`demand list --active`) is resumed instead of opening another." if lean and not survey else
         "2. **Which demand:** the one in the request, if it names one (e.g. `1234` → `us-1234`, `bug-5678`); "
         "otherwise the folder's (`demand`, when the chat is in a worktree); otherwise the only active one in this "
         "repository. More than one candidate, or none and no request: ask the user, with the options. **Demand "
         "without a card** (a free-form improvement, a text request): the id is `<type>-<slug>`, the conventional "
         "commits type (`feat`, `fix`, `refactor`, `perf`, `test`, `docs`, `chore`) and a short slug of the "
         "request, e.g. `feat-panel-v5`, `fix-terminal-registry`; if it already exists, `-2`."),
        *(["3. **Resume:** if the demand already has `survey-<id>.md`, read only it and what changed on the card; "
           "what the exploration already answered does not go back to the explorer.",
           f"4. **New:** `{aidw} demand set <id> --status active --step UNDERSTAND --title \"<title>\"` and follow "
           "the steps (*STEPS*)."] if survey else
          ["3. **Resume:** if the demand already has `demand.json`, do not start over: read only what its folder "
           "already has (the summary, the newest report, `learnings-<id>.md`) and continue from the recorded step; "
           "what an exploration already answered does not go back to the explorer.",
           f"4. **New:** `{aidw} demand set <id> --status active --step UNDERSTAND --title \"<title>\"` and follow "
           "the steps (*STEPS*)."] if lean else [
        "3. **Resume:** if the demand already has `demand.json`, **do not start over** — read its folder (plan, "
        "triages, reviews, `state.md`) and continue from the recorded step (`step`). Exception: a demand that only "
        "had a survey (`survey-<id>.md` and no plan), called to implement: close the survey with "
        f"`{aidw} demand set <id> --step DONE` and start its workflow at `EXPLORE` (`--status active`), "
        "reusing the survey (section *Survey*)."
        + (" In T3 Code, a demand that already has its own T3 thread (`t3_thread.link` in `demand show <id>`) "
           "continues there: give the user that link unless this is that thread. In T3 Code, as soon as the "
           f"demand is chosen check `{aidw} worktree list --json`; if the demand has AiDW worktrees from before "
           "(not `layout: \"t3\"`), ask the user before anything else, even when the current step changes no code, "
           f"whether to move the demand to its own T3 thread now (`{aidw} worktree t3-migrate --demand <id>`, "
           "recommended: its worktrees then show in the thread's panel) or to continue in this chat without the panel."
           if codex else
           " In T3 Code, a demand that already has its own T3 thread (`t3_thread.link` in `demand show <id>`) "
           "continues there: give the user that link unless this is that thread. In T3 Code, as soon as the "
           f"demand is chosen run `{aidw} session bind --demand <id>`; if it reports `t3_migrate` (AiDW worktrees "
           "from before), ask the user before anything else, even when the current step changes no code, whether "
           f"to move the demand to its own T3 thread now (`{aidw} worktree t3-migrate --demand <id>`, recommended: "
           "its worktrees then show in the thread's panel) or to continue in this chat without the panel."),
        f"4. **New:** `{aidw} demand set <id> --status active --step UNDERSTAND --title \"<title>\"` and follow "
        "the flow. A request to review someone else's PR (`pr <n>`, a PR link, \"review the PR\"): workflow "
        "`pr-review` (section *PR review*), with no plan or implementation. A survey or estimate request "
        "(`survey <id>`, \"estimate\", \"how many points\"): workflow `survey` (section *Survey*).",
        f"5. **At each step** (each action of *NEXT ACTION*): `{aidw} demand set <id> --step <ACTION>`; at the "
        "end, `--status done`. A read-only request (explain, analyze) does not open a demand."]),
        *([workspace] if workspace else []), "",
        m["md"].strip(), "",
    ]
    text = "\n".join(lines)
    return codex_commands(text) if codex else text


def list_skill(plugin: str, provider: str = "claude", language: str = DEFAULT_LANGUAGE) -> str:
    """`/aidw:list`: the unfinished demands of the active context, grouped, and closing the abandoned ones (dropped).
    Outside orchestrator mode: no agent, no flow; it only reads demand.json and, with the user's OK, sets a status."""
    codex = provider == "codex"
    aidw = aidw_command(True)
    go = "$aidw go" if codex else f"/{plugin} go"
    done = "$aidw-done" if codex else f"/{plugin}:done"
    description = (f"{PLUGIN_GUARD} Lists the unfinished demands of the active context (not closed by done or "
                   "dropped), grouped by whose turn it is, and closes the abandoned ones as dropped with the user's OK.")
    return "\n".join([
        "---", f"name: {CODEX_NS + 'list' if codex else 'list'}",
        f"description: {json.dumps(description, ensure_ascii=False)}",
        *([] if codex else ["disable-model-invocation: true"]), "---", "",
        f"<!-- {GENERATED_MARK} install; do not edit: change the sources and run `python aidw.py install`. -->", "",
        "# Open demands", "",
        "Request (may be empty): $ARGUMENTS", "",
        "This command does not enter orchestrator mode and delegates to no agent: it reads the demands and, only "
        "with the user's OK, closes some of them.", "",
        f"1. **List.** Empty request: `{aidw} demand list --active` (already grouped: your turn, waiting outside "
        f"AiDW, paused, idle). `all`: `{aidw} demand list` (every demand, flat). A number of days "
        f"(`30`): `{aidw} demand list --active --stale-days 30`. Show the output as a short table per group, the "
        "headings in the user's language, keeping each id, step, idle days, title (shortened if long), PRs, "
        f"note and T3 thread link (`continue in <link>`, as a clickable link); no extra commentary. Nothing open: say so in one line.",
        f"2. **Next step per group**, one line under the table: *your turn* and *idle* resume with `{go} <id>`; "
        "*waiting outside AiDW* (code review, QA, UX) waits for the team, and the user moves it when it comes back; "
        f"*paused* resumes with `{go} <id>`.",
        "3. **Closing.** Demands that look abandoned — idle ones, and tests or smoke runs (an id or title that says "
        "so) — go into **one** question: which to close as `dropped` (none is the default). Never close on your "
        f"own. `drop <id> [<id>…] [reason]` in the request is that OK already. For each chosen id: "
        f"`{aidw} demand set <id> --status dropped --note \"<reason, or 'dropped from the list'>\"`. `dropped` "
        f"closes without `{done}`: no knowledge note and no commit of the context; a demand whose learnings "
        f"matter goes through `{done}` instead (say so when the demand has a `learnings-*.md` in its folder). An "
        f"active worktree of a dropped demand stays where it is: say `{aidw} worktree remove <id>` and leave it "
        f"to the user. Reopening is `{aidw} demand set <id> --status active`.",
        f"Answer the user in {language_label(language)}.", "",
    ])


def diff_mode(plugin: str, language: str = DEFAULT_LANGUAGE) -> str:
    """`/aidw diff`, Claude only: the diff panel follows the session folder, and Codex has no `EnterWorktree`. It
    does not leave the chat or orchestrator mode."""
    aidw = aidw_command(True)
    return "\n".join([
        f"<!-- {GENERATED_MARK} install; do not edit: change the sources and run `python aidw.py install`. -->", "",
        "# Diff per demand repository", "",
        "The request is the text after `diff` (may be empty).", "",
        f"1. **Where the chat is:** `{aidw} project detect --json` in the current folder. `demand` is the demand (in "
        "the worktree or the demand folder); otherwise, this session's demand; otherwise `demand list --active "
        "--json`, and ask if there is more than one.",
        f"2. **Worktrees:** `{aidw} worktree list --json`, the `active` ones of that demand, in list order (creation "
        "order). Each has `folder` (the repository, e.g. `App.Front`), `branch`, `base` and `path`. "
        f"With none (repositories used in place, as in an imported demand): the `repos` of `{aidw} demand show "
        "<id>`, in order; `folder` is the last part of the `path`.",
        "3. **Target:**",
        "   - empty: the repository **after** the one the chat is in, wrapping to the first after the last; outside "
        "all of them (in the demand folder, for example), the first;",
        "   - `exit`: the demand folder (the parent folder of its worktrees; with no worktree, the state folder, the "
        "`folder` of `demand show`);",
        "   - a name: the `folder` that matches it, case-insensitive; a fragment works (`front`). None or "
        "more than one: list the `folder`s and ask.",
        "   With a single worktree, empty and its name both lead to it; if the chat is already there, say so and stop.",
        "4. **Change the session folder.** The Claude desktop app has the tool "
        "`mcp__ccd_directory__change_directory` (if it is deferred, load it with ToolSearch "
        "`select:mcp__ccd_directory__change_directory`): call it with `path` = the target worktree's `path`, or the "
        "demand folder for `exit`. It is what takes the diff panel along; the folder changes when this answer ends, "
        "and the user may have to approve the folder. Do not use `EnterWorktree` in the app: it changes only Claude "
        "Code's folder and the panel stays behind.",
        "5. **Without that tool (terminal):** if the session entered a worktree with `EnterWorktree`, leave with "
        "`ExitWorktree` and `action: \"keep\"`, never `remove`; it returns to the folder where the session opened. "
        "For `exit`, stop there. Then `EnterWorktree` with "
        "`name: \"<demand>/<folder>\"` (e.g. `us-123/App.Front`); the AiDW hook returns the "
        "path. Do not use `path`: Claude only accepts a worktree of the repository where the chat opened.",
        "   - **In T3 Code:** there is no `change_directory` and no need: the demand's own thread already shows "
        "every repository of its task folder in the diff panel. From another thread, give the user the demand's "
        "T3 link (`continue in <link>` from `session bind --demand <id>`).",
        f"6. Answer in {language_label(language)}, in up to 3 lines: where the chat is now (repository and branch, or the demand folder), "
        "`git -C <path> diff --stat <base>...HEAD` summarized and the next one in the cycle (`/" + plugin + " diff`). "
        "The diff panel shows that repository; in the demand folder it is empty. Orchestrator mode continues: the "
        "adjustments the user points out enter the flow as always (triage and a task for the agent, with the "
        "absolute path).",
        "",
    ])


def build_plugin(cfg: dict, catalog: dict, rep: Report) -> dict | None:
    """Renders the local marketplace with the `aidw` plugin (active context content): {relative path: bytes}."""
    if cfg["provider"]["name"] != "claude":
        rep.error("the plugin install is Claude's; for Codex use `install --provider codex` (agents and skills)")
        return None
    if cfg["delegation"]["mode"] != "native":
        rep.error('the global install uses native subagents: use [delegation] mode = "native" (headless stays '
                  "only as the executor, `aidw.py delegate`, whose inputs `apply` writes under .aidw/)")
        return None
    ctx = load_context(cfg, rep)
    plugin = plugin_name(ctx)
    base = f"plugins/{plugin}"
    plugin_dir = MARKETPLACE_DIR / base
    b = build(cfg, catalog, rep, ns=f"{plugin}:", ref_dir=plugin_dir / "reference")
    if b is None:
        return None
    resolved, ctx = b["resolved"], b["ctx"]
    files: dict[str, bytes] = {}

    def put(rel_path: str, text: str) -> None:
        files[rel_path] = text.encode("utf-8")

    for role, g in b["agents"].items():
        a = resolved[role]
        put(f"{base}/agents/{a['name']}.md",
            render_claude_subagent(role, a, g["meta"], g["prompt"], a["effort"], a["name"], ctx, b["servers"],
                                   a["model"], ns=f"{plugin}:", guard=PLUGIN_GUARD))
    for name, src in shipped_skills(b).items():
        for f in sorted(src.rglob("*")):
            if f.is_file():
                data = f.read_bytes()
                if f.name == "SKILL.md":
                    data = guard_skill(data.decode("utf-8")).encode("utf-8")
                elif f.suffix == ".md":  # skill references (e.g. context/references/*.md) also use {{root}}
                    data = data.replace(b"{{root}}", ROOT.as_posix().encode("utf-8"))
                files[f"{base}/skills/{name}/{f.relative_to(src).as_posix()}"] = data
    skill_dir = plugin_dir / "skills" / "aidw"
    put(f"{base}/skills/aidw/SKILL.md", aidw_skill(plugin, b, skill_dir))
    for mode in MODE_SOURCES:
        if mode != "pr-review":
            put(f"{base}/skills/aidw/modes/{mode}.md", mode_file(mode, plugin, b, skill_dir, language=ui_language(cfg)))
    put(f"{base}/skills/list/SKILL.md", list_skill(plugin, language=ui_language(cfg)))
    for name, r in b["orchestrator_refs"].items():
        put(f"{base}/reference/{name}.md", r["content"])
    py = f'python "{ROOT.as_posix()}/aidw.py"'
    put(f"{base}/hooks/hooks.json", json.dumps({"hooks": {
        "PreToolUse": [{"matcher": "Edit|Write|MultiEdit|NotebookEdit|Bash|PowerShell",
                        "hooks": [{"type": "command", "command": f'python "{GUARD_SCRIPT.as_posix()}"'}]}],
        "UserPromptSubmit": [{"hooks": [{"type": "command", "command": f'python "{GUARD_SCRIPT.as_posix()}"'}]}],
        "SessionStart": [{"matcher": "startup|compact|resume",
                          "hooks": [{"type": "command", "command": f'python "{GUARD_SCRIPT.as_posix()}"'}]}],
        "WorktreeCreate": [{"hooks": [{"type": "command", "command": f"{py} worktree hook-create"}]}],
        "WorktreeRemove": [{"hooks": [{"type": "command", "command": f"{py} worktree hook-remove"}]}],
    }}, indent=2, ensure_ascii=False) + "\n")
    version = f"{PLUGIN_VERSION_BASE}-{sha(b''.join(k.encode() + v for k, v in sorted(files.items())))[:10]}"
    description = "AiDW — orchestrator and specialized agents"
    put(f"{base}/.claude-plugin/plugin.json", json.dumps(
        {"name": plugin, "version": version, "description": description, "author": {"name": "AiDW"}},
        indent=2, ensure_ascii=False) + "\n")
    entries = [{"name": plugin, "source": f"./{base}", "description": description}]
    put(".claude-plugin/marketplace.json", json.dumps(
        {"name": MARKETPLACE_NAME, "owner": {"name": "AiDW"},
         "description": "Plugins generated by AiDW on this machine (python aidw.py install).",
         "plugins": entries},
        indent=2, ensure_ascii=False) + "\n")
    return {"plugin": plugin, "version": version, "files": files, "ctx": ctx, "build": b}


def global_managed_settings(cfg: dict, ctx: dict | None, servers: dict) -> dict:
    """What AiDW adds to ~/.claude/settings.json (layer 1 of D3 in plan v3)."""
    perms = ctx.get("permissions", {}) if ctx else {}
    # The common spellings of the same path (models vary): with/without quotes, / or \, and /c/... in Git Bash.
    posix, windows = (ROOT / "aidw.py").as_posix(), win(ROOT / "aidw.py")
    drive = re.match(r"^([A-Za-z]):/(.*)$", posix)
    gitbash = f"/{drive.group(1).lower()}/{drive.group(2)}" if drive else posix
    forms = {"Bash": list(dict.fromkeys([f'"{posix}"', posix, f'"{windows}"', gitbash])),
             "PowerShell": list(dict.fromkeys([f'"{posix}"', posix, f'"{windows}"', windows]))}
    aidw_rules = [f"{tool}(python {form} {sub})" for tool, tool_forms in forms.items() for form in tool_forms
                  for sub in ("record *", "status", "status *", "doctor", "project *", "demand *", "session *",
                              "worktree *",
                              "context *", "kb *")]
    return {
        "allow": list(dict.fromkeys([*perms.get("allow", []), *aidw_rules,
                                     *[f"mcp__{k}" for k, s in servers.items() if s.get("allow")]])),
        "ask": list(dict.fromkeys([*cfg["policies"]["ask"], *perms.get("ask", []),
                                   *expand_git_ask(perms.get("git_ask", []))])),
        "deny": list(dict.fromkeys([*cfg["policies"]["deny"], *perms.get("deny", [])])),
        # the session may be in any folder: AiDW (demand state), the projects and the worktrees
        "additionalDirectories": list(dict.fromkeys([ROOT.as_posix(), *project_dirs(cfg, ctx),
                                                     worktree_root(cfg).as_posix()])),
        "env": {k: str(v) for k, v in ctx.get("env", {}).items()} if ctx else {},
    }


def merge_owned(existing: list, owned_before: list, managed: list) -> tuple[list, list]:
    """(final list, AiDW's items). An item the user already had stays theirs and is never removed."""
    kept = [x for x in existing if x not in owned_before]
    owned = [x for x in managed if x not in kept]
    return kept + owned, owned


def merge_user_settings(managed: dict, owned_before: dict, dry: bool, rep: Report) -> dict | None:
    """Applies to ~/.claude/settings.json only what belongs to AiDW; returns what is now AiDW's."""
    try:
        data = json.loads(USER_SETTINGS.read_text(encoding="utf-8")) if USER_SETTINGS.exists() else {}
    except json.JSONDecodeError:
        rep.error(f"{USER_SETTINGS} is not valid JSON; fix the file before installing")
        return None
    owned: dict = {}
    perms = data.setdefault("permissions", {})
    for key in ("allow", "ask", "deny", "additionalDirectories"):
        merged, owned[key] = merge_owned(perms.get(key, []), owned_before.get(key, []), managed.get(key, []))
        if merged:
            perms[key] = merged
        else:
            perms.pop(key, None)
    if not perms:
        data.pop("permissions")
    env = data.setdefault("env", {})
    for k, v in owned_before.get("env", {}).items():
        if env.get(k) == v:
            env.pop(k)
    owned["env"] = {}
    for k, v in managed.get("env", {}).items():
        if k not in env:  # a value the user already set wins
            env[k] = v
            owned["env"][k] = v
    if not env:
        data.pop("env")
    write_if_changed(USER_SETTINGS, json.dumps(data, indent=2, ensure_ascii=False) + "\n", dry, rep)
    return owned


def load_manifest() -> dict:
    try:
        return json.loads(INSTALL_MANIFEST.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def installed_plugins() -> dict[str, str]:
    """{"plugin@marketplace": version} from ~/.claude/plugins/installed_plugins.json."""
    try:
        data = json.loads((CLAUDE_HOME / "plugins" / "installed_plugins.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {k: (v[0].get("version") if isinstance(v, list) and v else "") for k, v in data.get("plugins", {}).items()}


def known_marketplaces() -> set[str]:
    try:
        return set(json.loads((CLAUDE_HOME / "plugins" / "known_marketplaces.json").read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError):
        return set()


def claude_cli(args: list[str], rep: Report, dry: bool) -> bool:
    shown = "claude " + " ".join(args)
    if dry:
        rep.info(f"(dry-run) {shown}")
        return True
    exe = shutil.which("claude")
    if not exe:
        rep.error(f"`claude` CLI not found; could not run `{shown}`")
        return False
    proc = subprocess.run([exe, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=300, cwd=Path.home())
    if proc.returncode != 0:
        rep.error(f"`{shown}` failed: {(proc.stderr or proc.stdout).strip()[-300:]}")
        return False
    rep.ok(shown)
    return True


def user_mcp_servers() -> dict[str, str] | None:
    """MCP servers visible outside any project (user scope)."""
    out = run(["claude", "mcp", "list"], cwd=Path.home())
    if out is None:
        return None
    return {m.group(1): m.group(3) for line in out.splitlines()
            if (m := re.match(r"^(.+?): (.+) - (.+)$", line.strip()))}


def mcp_add_args(key: str, s: dict) -> list[str]:
    if s["type"] == "http":
        return ["mcp", "add", "--scope", "user", "--transport", "http", key, s["url"]]
    env = [x for k, v in s.get("env", {}).items() for x in ("-e", f"{k}={v}")]
    return ["mcp", "add", "--scope", "user", *env, key, "--", s["command"], *s.get("args", [])]


def install(cfg: dict, catalog: dict, dry: bool, force: bool, skip_cli: bool, with_mcp: bool = False) -> bool:
    heading("Global install in Claude" + (" (dry-run)" if dry else ""))
    rep = Report()
    plug = build_plugin(cfg, catalog, rep)
    if plug is None:
        print("\nFix the errors above and run again.")
        return False
    manifest = load_manifest()
    if not manifest and MARKETPLACE_DIR.is_dir():
        rep.warn(f"{rel(MARKETPLACE_DIR)} exists, but the manifest is gone: there is no way to know what was changed "
                 "by hand or which settings rules were AiDW's; check ~/.claude/settings.json")
    plugin, version, files = plug["plugin"], plug["version"], plug["files"]
    rep.ok(f"plugin {plugin} {version}: {sum(1 for k in files if '/agents/' in k)} agents, "
           f"{len({k.split('/')[3] for k in files if '/skills/' in k})} skills")
    wanted = {f"{plugin}@{MARKETPLACE_NAME}": version}

    heading("Local marketplace (.aidw/marketplace)")
    old_hashes = manifest.get("files", {})
    conflicts = [k for k, h in old_hashes.items()
                 if (MARKETPLACE_DIR / k).is_file() and sha((MARKETPLACE_DIR / k).read_bytes()) != h]
    if conflicts and not force:
        for k in conflicts:
            rep.error(f"{k} was changed outside AiDW; change the sources (the file is generated) or run with --force")
        return False
    for k, content in files.items():
        path = MARKETPLACE_DIR / k
        if path.is_file() and path.read_bytes() == content:
            continue
        if dry:
            rep.info(f"(dry-run) {'update' if path.exists() else 'create'} {k}")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    for k in old_hashes:
        if k not in files and (MARKETPLACE_DIR / k).is_file():
            if dry:
                rep.info(f"(dry-run) remove {k}")
            else:
                (MARKETPLACE_DIR / k).unlink()
    if not dry:
        for d in sorted((x for x in MARKETPLACE_DIR.rglob("*") if x.is_dir()), key=lambda x: -len(x.parts)):
            if not any(d.iterdir()):
                d.rmdir()

    heading(f"User settings ({USER_SETTINGS})")
    owned = merge_user_settings(global_managed_settings(cfg, plug["ctx"], plug["build"]["servers"]),
                                manifest.get("settings", {}), dry, rep)
    if owned is None:
        return False
    rep.info("rules: " + ", ".join(f"{len(owned[k])} {k}" for k in ("allow", "ask", "deny")) +
             f"; allowed folders: {len(owned['additionalDirectories'])}")

    mcp_added = list(manifest.get("mcp_added", []))

    def save_manifest(cli_done: bool) -> None:
        if dry:
            return
        plugins = [*[k for k in manifest.get("plugins", []) if k not in wanted], *wanted]
        if cli_done:  # plugins from previous contexts were already uninstalled
            plugins = list(wanted)
        write_if_changed(INSTALL_MANIFEST, json.dumps({
            "generated_by": "aidw.py install", "plugin": plugin, "version": version, "plugins": plugins,
            "marketplace": MARKETPLACE_NAME, "context": plug["ctx"]["name"] if plug["ctx"] else None,
            "files": {k: sha(v) for k, v in files.items()}, "settings": owned,
            "mcp_added": sorted(set(mcp_added)), "cli": not skip_cli, "cli_done": cli_done,
            **({"codex": codex} if (codex := load_manifest().get("codex")) else {}),  # the Codex record stays
        }, indent=2, ensure_ascii=False) + "\n", dry, Report(quiet=True))

    save_manifest(cli_done=skip_cli)
    if not skip_cli:
        heading("Claude Code (plugin and MCPs)")
        installed = installed_plugins()
        for old in manifest.get("plugins", []):
            if old not in wanted and old in installed:
                claude_cli(["plugin", "uninstall", old], rep, dry)
        if MARKETPLACE_NAME not in known_marketplaces():
            claude_cli(["plugin", "marketplace", "add", str(MARKETPLACE_DIR)], rep, dry)
        elif any(installed.get(k) != v for k, v in wanted.items()):
            claude_cli(["plugin", "marketplace", "update", MARKETPLACE_NAME], rep, dry)
        for key, ver in wanted.items():
            if key not in installed:
                claude_cli(["plugin", "install", key], rep, dry)
            elif installed[key] != ver:
                claude_cli(["plugin", "update", key], rep, dry)
            else:
                rep.ok(f"plugin {key} already at version {ver}")
        present = user_mcp_servers()
        if present is None:
            rep.warn("could not run `claude mcp list`; user MCPs not checked")
        else:
            missing = [k for k in plug["build"]["servers"] if k not in present]
            # An MCP in user scope starts in EVERY Claude session, not only in AiDW: only with --mcp.
            if missing and not with_mcp:
                rep.info(f"Catalog MCPs outside user scope: {', '.join(missing)}. Outside AiDW the agents "
                         "go without them; `install --mcp` registers them (they start in every Claude session)")
            for k in missing if with_mcp else []:
                if claude_cli(mcp_add_args(k, plug["build"]["servers"][k]), rep, dry) and not dry:
                    mcp_added.append(k)
    if rep.errors:
        save_manifest(cli_done=False)
        print(f"\n{len(rep.errors)} error(s) in Claude Code. Files and settings already recorded in the manifest; "
              "fix them and run `install` again (or `uninstall` to undo).")
        return False
    save_manifest(cli_done=True)
    print(f"\nDone{' (nothing was changed: dry-run)' if dry else ''}. In any folder, open a new chat and "
          f"call /{plugin} <demand or text>.")
    return True


def uninstall(dry: bool, skip_cli: bool) -> bool:
    heading("Global uninstall from Claude" + (" (dry-run)" if dry else ""))
    rep = Report()
    manifest = load_manifest()
    if not manifest:
        if MARKETPLACE_DIR.is_dir() or INSTALL_MANIFEST.exists():
            where = rel(MARKETPLACE_DIR) if MARKETPLACE_DIR.is_dir() else rel(INSTALL_MANIFEST)
            rep.warn(f"manifest missing or unreadable ({rel(INSTALL_MANIFEST)}), and install leftovers remain in "
                     f"{where}: "
                     "without it there is no way to know what is AiDW's. Remove by hand the plugin (`claude plugin "
                     f"uninstall`), the {MARKETPLACE_NAME} marketplace and the AiDW rules in ~/.claude/settings.json")
            return False
        rep.info("nothing installed by AiDW (no .aidw/install-manifest.json)")
        return True
    if not skip_cli and manifest.get("cli", True):
        installed = installed_plugins()
        for key in manifest.get("plugins", []):
            if key in installed:
                claude_cli(["plugin", "uninstall", key], rep, dry)
        if manifest.get("marketplace") in known_marketplaces():
            claude_cli(["plugin", "marketplace", "remove", manifest["marketplace"]], rep, dry)
        for k in manifest.get("mcp_added", []):
            claude_cli(["mcp", "remove", "--scope", "user", k], rep, dry)
        cache = CLAUDE_HOME / "plugins" / "cache" / MARKETPLACE_NAME
        if cache.is_dir():
            if dry:
                rep.info(f"(dry-run) remove {cache}")
            else:
                shutil.rmtree(cache)
                rep.ok(f"removed {cache}")
    merge_user_settings({}, manifest.get("settings", {}), dry, rep)
    if not dry:  # `marketplace remove` leaves `extraKnownMarketplaces: {}` behind
        try:
            data = json.loads(USER_SETTINGS.read_text(encoding="utf-8"))
            if data.get("extraKnownMarketplaces") == {}:
                data.pop("extraKnownMarketplaces")
                write_if_changed(USER_SETTINGS, json.dumps(data, indent=2, ensure_ascii=False) + "\n", dry, rep)
        except (OSError, json.JSONDecodeError):
            pass
    for k, h in manifest.get("files", {}).items():
        path = MARKETPLACE_DIR / k
        if not path.is_file():
            continue
        if sha(path.read_bytes()) != h:
            rep.warn(f"{k} was changed outside AiDW; kept")
        elif not dry:
            path.unlink()
    if not dry:
        if MARKETPLACE_DIR.is_dir():
            for d in sorted((x for x in MARKETPLACE_DIR.rglob("*") if x.is_dir()), key=lambda x: -len(x.parts)):
                if not any(d.iterdir()):
                    d.rmdir()
            if not any(MARKETPLACE_DIR.iterdir()):
                MARKETPLACE_DIR.rmdir()
        if not rep.errors:
            cur = load_manifest()
            kept = {k: cur[k] for k in ("codex", "gemini") if cur.get(k)}
            if kept:  # Codex or Gemini is still installed: only their records stay
                write_if_changed(INSTALL_MANIFEST, json.dumps(kept, indent=2, ensure_ascii=False) + "\n",
                                 dry, Report(quiet=True))
            else:
                INSTALL_MANIFEST.unlink()
    print(f"\nDone{' (nothing was changed: dry-run)' if dry else ''}"
          f"{f' with {len(rep.errors)} error(s)' if rep.errors else ''}.")
    return not rep.errors


def check_global_install(cfg: dict, catalog: dict, rep: Report) -> None:
    heading("Global install (Claude)")
    manifest = load_manifest()
    if not manifest:
        rep.info("not installed yet: run `python aidw.py install` so `/aidw` shows up in any folder")
        return
    plugins = manifest.get("plugins") or []
    if not plugins or not isinstance(manifest.get("settings"), dict):
        rep.error(f"{rel(INSTALL_MANIFEST)} malformed — run `python aidw.py install` again")
        return
    key = plugins[-1]
    plug = build_plugin(cfg, catalog, Report(quiet=True))
    if plug is None:
        rep.error("the configuration has errors — run `python aidw.py install` to see which")
        return
    if plug["version"] != manifest.get("version"):
        rep.warn(f"the sources changed since the install ({manifest.get('version')} → {plug['version']}) — "
                 "run `python aidw.py install`")
    elif manifest.get("cli", True) and not manifest.get("cli_done", True):
        rep.warn("the last install stopped at Claude Code (plugin or MCP) — run `python aidw.py install`")
    elif manifest.get("cli", True):
        installed = installed_plugins().get(key)
        if installed is None:
            rep.warn(f"plugin {key} does not show up in Claude — run `python aidw.py install`")
        elif installed != manifest["version"]:
            rep.warn(f"Claude has {key} {installed}, and the generated one is {manifest['version']} (the desktop app "
                     "uses the cache) — run `python aidw.py install`")
        else:
            rep.ok(f"plugin {key} {installed}, up to date with the sources")
    try:
        data = json.loads(USER_SETTINGS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    perms = data.get("permissions", {})
    missing = [f"{k}: {x}" for k in ("allow", "ask", "deny", "additionalDirectories")
               for x in manifest.get("settings", {}).get(k, []) if x not in perms.get(k, [])]
    if missing:
        rep.warn(f"{len(missing)} AiDW rule(s) missing from {USER_SETTINGS} (e.g. {missing[0]}) — "
                 "run `python aidw.py install`")
    else:
        rep.ok(f"AiDW global rules present in {USER_SETTINGS}")


# ---------------------------------------------------------------------------
# Project, demand and worktree (aidw.py project detect / worktree ...)
# ---------------------------------------------------------------------------

def norm_path(p: Path | str) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def path_inside(child: Path | str, parent: Path | str) -> bool:
    c, par = norm_path(child), norm_path(parent)
    return c == par or c.startswith(par.rstrip("\\/") + os.sep)


def git_proc(repo: Path | str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=600)


def git_out(repo: Path | str, *args: str) -> str | None:
    proc = git_proc(repo, *args)
    return proc.stdout.strip() if proc.returncode == 0 else None


def repo_info(path: Path | str) -> dict | None:
    """Working tree root, main repository (even from inside a worktree) and branch."""
    top = git_out(path, "rev-parse", "--show-toplevel")
    common = git_out(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not top or not common:
        return None
    common_path = Path(common)
    main = common_path.parent if common_path.name == ".git" else Path(top)
    return {"root": Path(top).as_posix(), "main": main.as_posix(), "name": main.name,
            "is_worktree": norm_path(top) != norm_path(main),
            "branch": git_out(path, "rev-parse", "--abbrev-ref", "HEAD") or ""}


def load_registry() -> dict:
    try:
        data = json.loads(REGISTRY_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    data.setdefault("worktrees", [])
    return data


def save_registry(reg: dict) -> None:
    REGISTRY_FILE.parent.mkdir(parents=True, exist_ok=True)
    REGISTRY_FILE.write_text(json.dumps(reg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def system_for(ctx: dict | None, main: str) -> str | None:
    for key, sysdef in (ctx.get("systems", {}) if ctx else {}).items():
        if any(norm_path(r) == norm_path(main) for r in sysdef.get("repos", [])):
            return key
    return None


def write_json_atomic(path: Path, data) -> None:
    """Writes to a temp file and swaps it in at once: a reader never sees a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def demand_path(ctx: dict | None, demand: str) -> Path:
    return state_dir(ctx) / demand / "demand.json"


def load_demand(ctx: dict | None, demand: str) -> tuple[dict | None, str, str]:
    """(data, warning, warning kind: "" | "corrupt" | "context"). An unreadable file becomes a .bak (it never
    vanishes silently); a demand from another context is not this session's (two contexts without their own
    state_dir share the state/ folder)."""
    path = demand_path(ctx, demand)
    if not path.exists():
        return None, "", ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        backup = path.with_name(f"demand.json.{datetime.now().strftime('%Y%m%d%H%M%S')}.bak")
        os.replace(path, backup)
        return None, f"demand.json unreadable; saved to {backup.as_posix()} and recreated (check the history)",             "corrupt"
    mine = ctx["name"] if ctx else None
    if data.get("context", mine) != mine:
        return None, f"demand {demand} belongs to context {data.get('context')!r}, not {mine!r}", "context"
    return data, "", ""


def update_demand_file(ctx: dict | None, demand: str, repo_entry: dict) -> Path:
    """demand.json in the demand folder: one item per repository (a demand may touch more than one)."""
    data, _, _ = load_demand(ctx, demand)
    data = data or {"id": demand, "context": ctx["name"] if ctx else None, "status": "active", "repos": []}
    data["repos"] = [r for r in data.get("repos", []) if norm_path(r["repo"]) != norm_path(repo_entry["repo"])]
    data["repos"].append(repo_entry)
    data["updated"] = datetime.now().isoformat(timespec="seconds")
    path = demand_path(ctx, demand)
    write_json_atomic(path, data)
    return path


def default_base(main: Path) -> str:
    """The remote's default branch (origin/HEAD); with no remote, the working copy's current branch."""
    head = git_out(main, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    return head or git_out(main, "rev-parse", "--abbrev-ref", "HEAD") or "HEAD"


def find_worktree(reg: dict, target: str, repo: str | None = None) -> list[dict]:
    """Entries by worktree path or by demand id (optionally only for one repository)."""
    hits = [e for e in reg["worktrees"] if norm_path(e["path"]) == norm_path(target)]
    if not hits:
        hits = [e for e in reg["worktrees"] if e["demand"] == target]
    if repo:
        main = (repo_info(repo) or {}).get("main", repo)
        hits = [e for e in hits if norm_path(e["repo"]) == norm_path(main)]
    return hits


def pr_ref(pr: str) -> str:
    return f"refs/aidw/pr/{pr}/merge"


def fetch_pr(main: Path, pr: str) -> tuple[dict | None, str]:
    """Fetches the PR already merged into the target (`refs/pull/<n>/merge`, on Azure Repos and GitHub):
    {head, base, source}. `head` is that merge, `base` the target (1st parent) and `source` the PR tip (2nd parent)."""
    proc = git_proc(main, "fetch", "-q", "origin", f"+refs/pull/{pr}/merge:{pr_ref(pr)}")
    if proc.returncode != 0:
        return None, (f"refs/pull/{pr}/merge not found on origin of {main.as_posix()}: the PR is not from this "
                      "repository, was already completed or conflicts with the target (with a conflict the server "
                      "does not generate the merge) "
                      f"(git: {(proc.stderr or proc.stdout).strip()[-200:]})")
    head = git_out(main, "rev-parse", pr_ref(pr)) or ""
    parents = (git_out(main, "rev-list", "--parents", "-n", "1", head) or "").split()[1:]
    return {"head": head, "base": parents[0] if parents else head,
            "source": parents[1] if len(parents) > 1 else head}, ""


def write_pr_diff(ctx: dict | None, demand: str, main: Path, name: str, args: list[str]) -> str:
    """Writes `git diff <args>` (raw bytes) to the demand folder; returns the path."""
    folder = state_dir(ctx) / demand
    folder.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(["git", "-C", str(main), "diff", *args], capture_output=True, timeout=600)
    (folder / name).write_bytes(proc.stdout)
    return (folder / name).as_posix()


def pr_refresh(ctx: dict | None, e: dict, reg: dict) -> dict:
    """Same PR again: did the author update it? Moves the worktree (detached, no local changes) to the new version
    and writes the diff of what changed since the reviewed version, only in the PR's files."""
    main, path, pr = Path(e["repo"]), Path(e["path"]), e["pr"]
    if git_out(path, "status", "--porcelain"):
        return {"ok": False, "error": f"{e['path']} has local changes; the PR worktree is read-only (discard them)"}
    new, error = fetch_pr(main, pr)
    if new is None:
        return {"ok": False, "error": error}
    if new["head"] == e["head"]:
        return {"ok": True, "created": False, "updated": False, **e}
    proc = git_proc(path, "checkout", "-q", "--detach", new["head"])
    if proc.returncode != 0:
        return {"ok": False, "error": f"could not update the worktree: {(proc.stderr or proc.stdout).strip()[-300:]}"}
    files = set()
    for v in (e, new):
        files |= set((git_out(main, "diff", "--name-only", v["base"], v["head"]) or "").splitlines())
    rnd = len(e.get("versions", [e["head"]])) + 1
    folder = wt_folder(e)
    incremental = write_pr_diff(ctx, e["demand"], main, f"diff-pr{pr}-{folder}-r{rnd}.patch",
                                [e["head"], new["head"], "--", *sorted(files)])
    full = write_pr_diff(ctx, e["demand"], main, f"diff-pr{pr}-{folder}.patch", [new["base"], new["head"]])
    previous = e["head"]
    e.update(new, versions=[*e.get("versions", [previous]), new["head"]])
    save_registry(reg)
    update_demand_file(ctx, e["demand"], {k: e[k] for k in ("repo", "path", "branch", "base", "system", "pr", "head",
                                                            "source")})
    return {"ok": True, "created": False, "updated": True, "previous": previous, "round": rnd, "diff": full,
            "incremental_diff": incremental, **e}


def fresh_base(main: Path, base: str) -> tuple[str, str]:
    """Replaces a stale local base with `origin/<base>` (the local `desenvolvimento` branch got stale; 2026-11-04)."""
    if base.startswith("origin/") or git_proc(main, "rev-parse", "--verify", "-q", f"refs/heads/{base}").returncode:
        return base, ""
    remote = f"origin/{base}"
    if git_proc(main, "rev-parse", "--verify", "-q", f"refs/remotes/{remote}").returncode:
        return base, ""
    local, upstream = git_out(main, "rev-parse", base), git_out(main, "rev-parse", remote)
    if local == upstream:
        return base, ""
    if git_proc(main, "merge-base", "--is-ancestor", base, remote).returncode == 0:
        return remote, f"local branch {base} is behind {remote}: the base used is {remote}"
    return base, f"local branch {base} has commits that are not in {remote}: the base used is the local one"


def t3_mcp_call(tool_name: str, arguments: dict, *, direct: bool = False) -> tuple[dict | None, str | None]:
    """Calls a T3 Code MCP tool via T3_ACP_MCP_CALL (Windows) or T3_ACP_MCP_NODE. Best-effort."""
    if os.environ.get("AIDW_SKIP_T3_SYNC") == "1":
        return None, "skipped"
    call_name = tool_name if direct else "tool_call"
    body = arguments if direct else {"name": tool_name, "arguments": arguments}
    payload = json.dumps(body, ensure_ascii=True)
    call_bin = os.environ.get("T3_ACP_MCP_CALL")
    node_bin = os.environ.get("T3_ACP_MCP_NODE")
    try:
        if call_bin:
            proc = subprocess.run([call_bin, call_name, "-"], input=payload, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=15)
        elif node_bin:
            entry = os.environ.get("T3_ACP_MCP_ENTRYPOINT")
            cmd = [node_bin, *([entry] if entry else []), "acp-mcp-call", call_name, payload]
            proc = subprocess.run(cmd, env={**os.environ, "ELECTRON_RUN_AS_NODE": "1"}, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=15)
        else:
            return None, "no_acp_bridge"
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, str(exc)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()[-300:] or f"exit {proc.returncode}"
        return None, err
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        return None, f"invalid T3 MCP JSON: {exc}"
    if not isinstance(data, dict):
        return None, "unexpected T3 MCP response"
    if data.get("isError"):
        parts = [c.get("text", "") for c in (data.get("content") or []) if isinstance(c, dict)]
        return None, "\n".join(parts).strip() or "T3 MCP tool error"
    sc = data.get("structuredContent")
    if isinstance(sc, dict):
        return sc, None
    for item in data.get("content") or []:
        if isinstance(item, dict) and isinstance(item.get("text"), str):
            try:
                parsed = json.loads(item["text"])
                if isinstance(parsed, dict):
                    return parsed, None
            except json.JSONDecodeError:
                pass
    return data, None


def t3_find_project(projects: list[dict], target_roots: list[Path]) -> dict | None:
    """Finds the non-deleted T3 project matching one of `target_roots` by exact workspaceRoot."""
    seen: list[str] = []
    for root in target_roots:
        key = norm_path(root)
        if key not in seen:
            seen.append(key)
    for key in seen:
        for proj in projects:
            if not isinstance(proj, dict) or proj.get("deletedAt"):
                continue
            ws = proj.get("workspaceRoot")
            if ws and norm_path(ws) == key:
                return proj
    return None


# ---------------------------------------------------------------------------
# T3 Code: the context project and one thread per demand (aidw.py t3 project / worktree t3-launch / adopt)
# ---------------------------------------------------------------------------
# T3's diff panel shows the repositories of the thread's task folder: the worktrees T3 itself creates when a thread is
# launched with `workspaceStrategy: worktree`. AiDW keeps one T3 project per context (a plain folder as root, the
# context's repositories and its demand folder as trackedFolders) and launches each code demand in its own thread;
# `worktree adopt` then registers the worktrees T3 created. The context repository root is never a trackedFolder:
# clicking it would make T3 create a worktree of the context on the demand branch.

T3_PROJECT_TOOLS = ("`t3_project_list` + `t3_project_create` / `t3_project_update` (Claude: "
                    "`mcp__t3-code__t3_project_list` / `mcp__t3-code__t3_project_create` / "
                    "`mcp__t3-code__t3_project_update`; ACP: via `tool_call`)")
T3_LAUNCH_TOOL = "`t3_thread_launch` (Claude: `mcp__t3-code__t3_thread_launch`; ACP: via `tool_call`)"
T3_PROJECTS_FILE = ROOT / "state" / "t3-projects.json"
T3_REVIEW_PREFIX = "review/"


def t3_userdata() -> Path:
    return Path(os.environ.get("AIDW_T3_USERDATA") or Path.home() / ".t3" / "userdata")


def t3_worktrees_dir() -> Path | None:
    """T3's "Worktree location" (settings.json `worktreesDirectory`): its task folders live in `<dir>/workspace`."""
    try:
        data = json.loads((t3_userdata() / "settings.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    value = data.get("worktreesDirectory") if isinstance(data, dict) else None
    return Path(os.path.expanduser(value)) if isinstance(value, str) and value.strip() else None


def t3_thread_link(thread: str) -> str:
    """`t3-thread://v2/<environmentId>/<threadId>`; empty when the environment id is unknown."""
    try:
        env_id = (t3_userdata() / "environment-id").read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return f"t3-thread://v2/{env_id}/{thread}" if env_id and thread else ""


def t3_saved_projects() -> dict:
    try:
        data = json.loads(T3_PROJECTS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def t3_save_project(ctx_name: str, project_id: str, workspace_root: str) -> None:
    data = t3_saved_projects()
    data[ctx_name] = {"id": project_id, "workspaceRoot": workspace_root}
    write_json_atomic(T3_PROJECTS_FILE, data)


def t3_folder(path: Path | str, name: str) -> dict:
    return {"path": os.path.normpath(str(path)), "name": name}


def t3_context_folders(ctx: dict, extra: list[Path] | None = None) -> tuple[list[dict], list[str]]:
    """trackedFolders the context project needs: every repository the context declares (plus `extra`) and the
    demand folder (`demandas`), never the context repository root."""
    warnings: list[str] = []
    repos: list[Path] = []
    for sysdef in ctx.get("systems", {}).values():
        repos += [Path(r) for r in sysdef.get("repos", [])]
    repos += list(extra or [])
    folders: list[dict] = []
    seen: set[str] = set()
    names: set[str] = set()
    for repo in repos:
        key = norm_path(repo)
        if key in seen:
            continue
        seen.add(key)
        if not repo.is_dir():
            warnings.append(f"repository {repo.as_posix()} does not exist; not tracked")
            continue
        name = repo.name if repo.name.lower() not in names else f"{repo.name} ({repo.parent.name})"
        names.add(name.lower())
        folders.append(t3_folder(repo, name))
    demands = state_dir(ctx)
    if norm_path(demands) == norm_path(ctx["dir"]):
        warnings.append("the context's state_dir is the context root itself: the demand folder is not tracked "
                        "(the context root is never a T3 trackedFolder)")
    else:
        demands.mkdir(parents=True, exist_ok=True)
        folders.append(t3_folder(demands, "demandas"))
    return folders, warnings


def t3_merge_folders(current: list, wanted: list[dict], drop: list[Path]) -> tuple[list[dict], list[str], list[str]]:
    """Keeps what the user added (only path and name), adds what is missing and drops `drop` (the context root)."""
    drop_keys = {norm_path(p) for p in drop}
    out: list[dict] = []
    keys: set[str] = set()
    removed: list[str] = []
    for f in current or []:
        if not isinstance(f, dict) or not f.get("path") or not f.get("name"):
            continue
        k = norm_path(f["path"])
        if k in drop_keys:
            removed.append(str(f["path"]))
            continue
        if k not in keys:
            keys.add(k)
            out.append({"path": str(f["path"]), "name": str(f["name"])})
    added: list[str] = []
    for f in wanted:
        if norm_path(f["path"]) not in keys:
            keys.add(norm_path(f["path"]))
            out.append(f)
            added.append(f["name"])
    return out, added, removed


def t3_context_project(cfg: dict, ctx: dict | None = None, extra: list[Path] | None = None) -> dict:
    """Ensures the active context's T3 project: title `<ctx>`, root `<worktree_root>/.t3-<ctx>` (a plain folder),
    trackedFolders = the context's repositories + its demand folder. Saves the project id in state/."""
    ctx = ctx or load_context(cfg, Report(quiet=True))
    if not ctx:
        return {"ok": False, "error": "no active context: the T3 project is per context"}
    root = worktree_root(cfg) / f".t3-{ctx['name']}"
    root.mkdir(parents=True, exist_ok=True)
    wanted, warnings = t3_context_folders(ctx, extra)
    ws = os.path.normpath(str(root))
    base = {"title": ctx["name"], "workspaceRoot": ws, "warnings": warnings}
    listed, err = t3_mcp_call("t3_project_list", {})
    if listed is None:
        if err in ("no_acp_bridge", "skipped"):
            saved = t3_saved_projects().get(ctx["name"], {})
            return {"ok": True, "synced": False, "needs_mcp": True, **base,
                    "project_id": saved.get("id") if norm_path(saved.get("workspaceRoot") or "") == norm_path(ws)
                    else None, "tracked_folders": wanted, "never": os.path.normpath(str(ctx["dir"]))}
        return {"ok": False, "error": err or "t3_project_list failed", **base}
    proj = t3_find_project(listed.get("projects") or [], [root])
    if proj is None:
        res, err = t3_mcp_call("t3_project_create", {"title": ctx["name"], "workspaceRoot": ws,
                                                     "createWorkspaceRootIfMissing": True, "trackedFolders": wanted})
        pid = (res or {}).get("projectId") or (res or {}).get("id") or ((res or {}).get("project") or {}).get("id")
        if res is None or not pid:
            return {"ok": False, "error": err or "t3_project_create returned no project id", **base}
        t3_save_project(ctx["name"], pid, ws)
        return {"ok": True, "synced": True, "created": True, "project_id": pid, **base,
                "added": [f["name"] for f in wanted], "removed": [], "tracked_folders": wanted}
    folders, added, removed = t3_merge_folders(proj.get("trackedFolders"), wanted, [ctx["dir"]])
    t3_save_project(ctx["name"], proj["id"], ws)
    out = {"ok": True, "synced": True, "created": False, "project_id": proj["id"], **base, "added": added,
           "removed": removed, "tracked_folders": folders}
    if added or removed:
        res, err = t3_mcp_call("t3_project_update", {"projectId": proj["id"], "trackedFolders": folders})
        if res is None:
            return {"ok": False, "error": err or "t3_project_update failed", **base, "project_id": proj["id"]}
    return out


def t3_prune_current_project(cfg: dict) -> dict:
    """One-shot cleanup of the old approach: drops the `<worktree_root>/...` entries AiDW added to the current
    project's trackedFolders (the project whose root is the current folder or the AiDW root)."""
    wt_root = worktree_root(cfg)
    listed, err = t3_mcp_call("t3_project_list", {})
    if listed is None:
        if err in ("no_acp_bridge", "skipped"):
            return {"ok": True, "needs_mcp": True, "remove_under": os.path.normpath(str(wt_root))}
        return {"ok": False, "error": err or "t3_project_list failed"}
    proj = t3_find_project(listed.get("projects") or [], [Path.cwd(), ROOT])
    if proj is None or path_inside(proj.get("workspaceRoot") or "", wt_root):
        return {"ok": True, "removed": []}
    stale = [str(f["path"]) for f in proj.get("trackedFolders") or []
             if isinstance(f, dict) and f.get("path") and path_inside(f["path"], wt_root)]
    if not stale:
        return {"ok": True, "removed": [], "project": proj.get("title")}
    folders, _, removed = t3_merge_folders(proj.get("trackedFolders"), [], [Path(p) for p in stale])
    res, err = t3_mcp_call("t3_project_update", {"projectId": proj["id"], "trackedFolders": folders})
    if res is None:
        return {"ok": False, "error": err or "t3_project_update failed"}
    return {"ok": True, "removed": removed, "project": proj.get("title")}


def t3_project_action(res: dict) -> str:
    """The exact MCP instruction when the shell has no ACP bridge."""
    if not res.get("needs_mcp"):
        return ""
    payload = {"title": res["title"], "workspaceRoot": res["workspaceRoot"], "createWorkspaceRootIfMissing": True,
               "trackedFolders": res["tracked_folders"]}
    return (f"[action] T3 Code: ensure the context project via {T3_PROJECT_TOOLS}. Find the project whose "
            f"workspaceRoot is {json.dumps(res['workspaceRoot'], ensure_ascii=False)}; if none, call "
            f"t3_project_create with {json.dumps(payload, ensure_ascii=False)}; if it exists, call t3_project_update "
            "with its projectId and trackedFolders = its current entries (only path and name) plus the missing ones of "
            f"{json.dumps(res['tracked_folders'], ensure_ascii=False)}, without the context root "
            f"{json.dumps(res['never'], ensure_ascii=False)}. Then pass the project id to `worktree t3-launch "
            "--project-id <id>`.")


def t3_command(cfg: dict, args: argparse.Namespace) -> int:
    result = t3_context_project(cfg)
    prune = t3_prune_current_project(cfg) if result.get("ok") else {}
    if prune:
        result["current_project_cleanup"] = prune
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    if not result["ok"]:
        print(f"[error] {result['error']}")
        return 1
    if result.get("needs_mcp"):
        print(t3_project_action(result))
        if prune.get("needs_mcp"):
            print(f"[action] T3 Code: in the current project, drop the trackedFolders under {prune['remove_under']} "
                  "(demand worktrees attached by an older AiDW), keeping the others.")
    else:
        verb = "created" if result.get("created") else "up to date" if not (result["added"] or result["removed"]) \
            else "updated"
        print(f"[ok]    T3 project {result['title']!r} ({result['project_id']}) {verb}: "
              f"{', '.join(f['name'] for f in result['tracked_folders'])}")
        if prune.get("removed"):
            print(f"[ok]    removed {len(prune['removed'])} stale worktree folder(s) from the current project")
    for w in result.get("warnings", []):
        print(f"[warn]  {w}")
    return 0


def t3_task_root(start: Path) -> Path | None:
    """The T3 task folder that contains `start`: `<worktreesDirectory>/workspace/<branch-slug>-<hash>`."""
    wdir = os.environ.get("AIDW_T3_WORKTREES") or t3_worktrees_dir()
    bases = [Path(wdir) / "workspace"] if wdir else []
    for base in bases:
        if path_inside(start, base) and norm_path(start) != norm_path(base):
            rel_parts = Path(os.path.relpath(os.path.abspath(start), os.path.abspath(base))).parts
            return base / rel_parts[0]
    for d in [start, *start.parents]:  # T3 default location unknown: the folder right under a `workspace`
        if d.parent.name.lower() == "workspace" and not (d / ".git").exists():
            return d
    return None


def t3_repo_worktrees(task_root: Path, depth: int = 10) -> list[Path]:
    """Git worktrees (a `.git` file) inside the task folder; never walks through a link."""
    found: list[Path] = []

    def walk(d: Path, level: int) -> None:
        if level > depth or is_link(d):
            return
        if (d / ".git").is_file():
            found.append(d)
            return
        try:
            children = sorted(c for c in d.iterdir() if c.is_dir())
        except OSError:
            return
        for c in children:
            walk(c, level + 1)

    walk(task_root, 0)
    return found


def t3_here(demand: str, data: dict | None) -> bool:
    """This thread is the demand's T3 thread, or its cwd is inside one of the demand's task folders."""
    thread = os.environ.get("T3CODE_THREAD_ID")
    if thread and (data or {}).get("t3_thread", {}).get("id") == thread:
        return True
    return any(e["demand"] == demand and e.get("task_root") and path_inside(os.getcwd(), e["task_root"])
               for e in load_registry()["worktrees"] if e.get("status") == "active")


def worktree_create(cfg: dict, repo: str, demand: str, slug: str = "", base: str = "", pr: str = "") -> dict:
    """Creates (or returns, if it exists) the demand's worktree. {ok, path, branch, base, ...} or {ok: False, error}.
    With `pr`: a detached, read-only worktree on the PR already merged into the target, to review someone else's PR."""
    ctx = load_context(cfg, Report(quiet=True))
    demand = demand.strip().lower()
    if not DEMAND_RE.match(demand):
        return {"ok": False, "error": f"invalid demand id {demand!r} (use lowercase letters, numbers and -)"}
    pr = str(pr or "").strip().lstrip("#")
    if pr and not pr.isdigit():
        return {"ok": False, "error": f"invalid PR number {pr!r}"}
    info = repo_info(repo)
    if info is None:
        return {"ok": False, "error": f"{repo} is not a Git repository"}
    main = Path(info["main"])
    reg = load_registry()
    for e in reg["worktrees"]:
        if e["demand"] == demand and norm_path(e["repo"]) == norm_path(main) and Path(e["path"]).is_dir():
            if pr and e.get("pr") == pr:
                return pr_refresh(ctx, e, reg)
            if pr or e.get("pr"):
                return {"ok": False, "error": f"demand {demand} already has a {main.name} worktree at {e['path']} "
                                              f"({'PR ' + e['pr'] if e.get('pr') else 'branch ' + e['branch']}); "
                                              "one repository per demand: use another demand for this PR"}
            return {"ok": True, "created": False, **e}
    folder = main.name
    if any(e["demand"] == demand and Path(e["repo"]).name.lower() == folder.lower()
           and norm_path(e["repo"]) != norm_path(main)
           for e in reg["worktrees"]):  # e.g. C:/Repos/Legacy/App and C:/Repos/New/App in the same demand
        folder = f"{main.name}.{main.parent.name}"
    path = worktree_root(cfg) / demand / folder  # the demand folder gathers the worktrees of all its repositories
    warnings = []
    # another demand repository's worktree_link (e.g. ../eCommerce) becomes the demand's worktree; the junction is
    # removed only right before `git worktree add` and comes back if it fails
    was_link = is_link(path) and norm_path(os.path.realpath(path)) == norm_path(os.path.realpath(main))
    if path.exists() and not was_link:
        return {"ok": False, "error": f"{path.as_posix()} already exists and is not in the AiDW registry; check and "
                                      "remove it by hand"}
    pr_info: dict = {}
    main_dirty = False
    if pr:  # no branch: `pr/<n>` is only the registry label
        branch = f"pr/{pr}"
        fetched, error = fetch_pr(main, pr)
        if fetched is None:
            return {"ok": False, "error": error}
        pr_info, base = fetched, fetched["base"]
    else:
        branch, base, error = plan_branch_base(ctx, main, demand, slug, base, warnings)
        if error:
            return {"ok": False, "error": error}
        main_dirty = bool(git_out(main, "status", "--porcelain"))
        if main_dirty:
            warnings.append("the main working copy has local changes; they do NOT go into the worktree")
    path.parent.mkdir(parents=True, exist_ok=True)
    if was_link:
        remove_link(path)
    if pr:
        proc = git_proc(main, "worktree", "add", "--detach", str(path), pr_info["head"])
    elif git_proc(main, "rev-parse", "--verify", "-q", f"refs/heads/{branch}").returncode == 0:
        proc = git_proc(main, "worktree", "add", str(path), branch)  # the branch already exists: reuse it
    else:
        proc = git_proc(main, "worktree", "add", "-b", branch, str(path), base)
    if proc.returncode != 0:
        if was_link and not path.exists():
            make_link(path, main)  # the build of the demand's other repositories still finds the dependency
        return {"ok": False, "error": f"git worktree add failed: {(proc.stderr or proc.stdout).strip()[-400:]}"}
    if was_link:
        warnings.append(f"{path.as_posix()} was a junction to {main.as_posix()}; it is now the demand's worktree, "
                        "and the build of the demand's other repositories now uses this version")
    links: list[str] = []
    try:
        make_dep_links(ctx, main, path, links)
    except (OSError, subprocess.CalledProcessError) as exc:
        for name in links:
            if is_link(path / name):
                remove_link(path / name)
        undone = git_proc(main, "worktree", "remove", "--force", str(path)).returncode == 0
        return {"ok": False, "error": f"failed to create the dependency junction ({exc}); " + (
            "the just-created worktree was undone" + ("" if pr else f" (branch {branch} remains, with no new commits)")
            if undone else
            f"and the worktree {path.as_posix()} could not be undone: remove it by hand (git worktree remove)")}
    system = system_for(ctx, main.as_posix())
    outside = link_outside(cfg, ctx, system, main, path, warnings)
    entry = {"demand": demand, "repo": main.as_posix(), "path": path.as_posix(), "branch": branch, "base": base,
             "links": links, "outside_links": outside, "status": "active", "context": ctx["name"] if ctx else None,
             "system": system, "layout": "demanda", "created_at": datetime.now().isoformat(timespec="seconds")}
    extra = {}
    if pr:
        entry.update(pr=pr, head=pr_info["head"], source=pr_info["source"], versions=[pr_info["head"]])
        extra["diff"] = write_pr_diff(ctx, demand, main, f"diff-pr{pr}-{path.name}.patch", [base, pr_info["head"]])
    reg["worktrees"].append(entry)
    save_registry(reg)
    keys = ("repo", "path", "branch", "base", "system") + (("pr", "head", "source") if pr else ())
    demand_file = update_demand_file(ctx, demand, {k: entry[k] for k in keys})
    return {"ok": True, "created": True, "main_dirty": main_dirty, "warnings": warnings,
            "demand_file": demand_file.as_posix(), **extra, **entry}


def plan_branch_base(ctx: dict | None, main: Path, demand: str, slug: str, base: str,
                     warnings: list) -> tuple[str, str, str]:
    """(branch, base, error) of a demand's worktree: `<branch_prefix><number>[-<slug>]` from the fetched base (default:
    origin's default branch; a stale local base becomes `origin/<base>`). Used by `create` and by `t3-launch`."""
    wt_cfg = ctx.get("worktree", {}) if ctx else {}
    number = re.sub(r"^[a-z]+-", "", demand)
    branch = f"{wt_cfg.get('branch_prefix', 'aidw/')}{number}" + (f"-{slugify(slug)[:40].strip('-')}" if slug else "")
    if git_proc(main, "check-ref-format", "--branch", branch).returncode != 0:
        return branch, base, f"invalid branch name: {branch}"
    if git_out(main, "remote"):
        if git_proc(main, "fetch", "-q", "origin").returncode != 0:
            warnings.append("git fetch origin failed; the base may be outdated")
    base = base or default_base(main)
    if git_proc(main, "rev-parse", "--verify", "-q", f"{base}^{{commit}}").returncode != 0:
        return branch, base, f"base {base!r} does not exist in {main.as_posix()}"
    base, note = fresh_base(main, base)
    if note:
        warnings.append(note)
    return branch, base, ""


def make_dep_links(ctx: dict | None, main: Path, path: Path, made: list) -> None:
    """Junctions for the untracked build dependencies (`[worktree] link`, default packages/ and node_modules/) that
    exist in the main working copy; appends each one to `made` as it is created (raises on failure)."""
    for name in (ctx.get("worktree", {}) if ctx else {}).get("link", DEFAULT_WORKTREE_LINKS):
        src, dst = main / name, path / name
        if src.is_dir() and not dst.exists():
            make_link(dst, src)
            made.append(name)


def link_outside(cfg: dict, ctx: dict | None, system: str | None, main: Path, path: Path, warnings: list) -> list[str]:
    """The system's `worktree_link`: neighboring folders the code reaches by relative path (e.g. HintPath
    `..\\..\\eCommerce\\...\\bin\\x.dll`). The same relative path, from the worktree, becomes a junction to what it
    resolves to from the main working copy. They live in the demand folder (or above, at the worktree root,
    shared); `remove` of the demand's last worktree removes those in its folder."""
    made = []
    rels = (ctx or {}).get("systems", {}).get(system or "", {}).get("worktree_link", [])
    registered = load_registry()["worktrees"] if rels else []
    for rel in rels:
        src, dst = Path(os.path.normpath(main / rel)), Path(os.path.normpath(path / rel))
        if norm_path(src) == norm_path(main):
            continue  # the list applies to all of the system's repositories; a repository does not link to itself
        if not path_inside(dst, worktree_root(cfg)) or path_inside(dst, path) or path_inside(src, main):
            warnings.append(f"worktree_link {rel!r} ignored: it must leave the repository and stay inside the "
                            "worktree root")
        elif not src.is_dir():
            warnings.append(f"worktree_link {rel!r}: {src.as_posix()} does not exist; the build may not find this "
                            "dependency")
        elif any(norm_path(x["path"]) == norm_path(dst) and norm_path(x["repo"]) == norm_path(src)
                 and x["status"] == "active" and Path(x["path"]).is_dir() for x in registered):
            continue  # the demand has a worktree of that repository there: the build uses the demand's version
        elif is_link(dst) and norm_path(os.path.realpath(dst)) == norm_path(os.path.realpath(src)):
            made.append(rel)  # already created by another worktree of the demand
        elif is_link(dst):  # points elsewhere (old config, another repository) or nowhere
            warnings.append(f"worktree_link {rel!r}: {dst.as_posix()} is a junction to somewhere else; check it and "
                            f"remove it by hand so it points to {src.as_posix()}")
        elif dst.exists():
            warnings.append(f"worktree_link {rel!r}: {dst.as_posix()} already exists and is not a junction; nothing "
                            "was done")
        else:
            try:
                make_link(dst, src)
                made.append(rel)
            except (OSError, subprocess.CalledProcessError) as exc:
                warnings.append(f"worktree_link {rel!r}: failed to create the junction ({exc})")
    return made


def worktree_state(e: dict) -> dict:
    """Current state: exists, uncommitted changes, commits ahead of/behind the base, published."""
    path = Path(e["path"])
    if not path.is_dir():
        return {"exists": False}
    status = git_proc(path, "status", "--porcelain")
    counts = git_proc(path, "rev-list", "--left-right", "--count", f"{e['base']}...HEAD")
    parts = counts.stdout.split()
    if status.returncode != 0 or counts.returncode != 0 or len(parts) != 2:
        failed = status if status.returncode != 0 else counts
        return {"exists": True, "error": f"could not check the worktree (git: "
                                         f"{(failed.stderr or failed.stdout).strip()[-200:] or 'unexpected output'})"}
    # a PR worktree has no branch: what it has is the PR's, which is already on the server
    published = bool(e.get("pr")) or bool(git_out(e["repo"], "branch", "-r", "--contains", e["branch"]))
    return {"exists": True, "dirty": bool(status.stdout.strip()), "ahead": int(parts[1]), "behind": int(parts[0]),
            "published": published}


def review_clean(e: dict) -> bool:
    """A T3 review worktree (`review/pr-<n>`) holds the PR as pending changes: it counts as clean while its files are
    exactly the PR's version (nothing changed beyond the PR, nothing untracked)."""
    path = e["path"]
    if git_proc(path, "diff", "--quiet", e["head"]).returncode != 0:
        return False
    return not (git_out(path, "ls-files", "--others", "--exclude-standard") or "").strip()


def prune_empty_dirs(folder: Path) -> None:
    """Removes the empty folders under (and including) `folder`, bottom-up; never enters or deletes a link."""
    if not folder.is_dir() or is_link(folder):
        return
    for child in list(folder.iterdir()):
        if child.is_dir() and not is_link(child):
            prune_empty_dirs(child)
    try:
        if not any(folder.iterdir()):
            folder.rmdir()
    except OSError:
        pass


def worktree_remove(target: str, repo: str | None = None, cfg: dict | None = None, migrated: bool = False) -> dict:
    """Removes only a clean, integrated worktree (no local changes; commits published or none ahead). `migrated`
    (internal, `worktree adopt`): its changes and commits already live, verified, in the demand's T3 worktree."""
    reg = load_registry()
    hits = find_worktree(reg, target, repo)
    if len(hits) != 1:
        return {"ok": False, "error": ("no AiDW worktree with that path or demand" if not hits else
                                       "more than one worktree for that demand; pass --repo")}
    e = hits[0]
    review = bool(e.get("review"))
    st = worktree_state(e)
    if st.get("exists"):
        if st.get("error"):
            return {"ok": False, "error": f"{st['error']}; nothing was removed (check by hand with git status/log)"}
        if st["dirty"] and not migrated and not (review and review_clean(e)):
            return {"ok": False, "error": f"{e['path']} has uncommitted changes" + (
                " beyond the PR" if review else "") + "; commit or discard them first"}
        if st["ahead"] and not st["published"] and not migrated:
            return {"ok": False, "error": f"branch {e['branch']} has {st['ahead']} unpublished commit(s); "
                                          "push (or discard the branch) before removing"}
        for name in e.get("links", []):  # junctions first: never delete recursively through one
            link = Path(e["path"]) / name
            if is_link(link):
                remove_link(link)
        args = ["worktree", "remove", *(["--force"] if (review or migrated) and st["dirty"] else []), e["path"]]
        proc = git_proc(e["repo"], *args)
        if proc.returncode != 0:
            return {"ok": False, "error": f"git worktree remove failed: {(proc.stderr or proc.stdout).strip()[-400:]}"}
    else:
        git_proc(e["repo"], "worktree", "prune")
    if e.get("pr"):
        git_proc(e["repo"], "update-ref", "-d", pr_ref(e["pr"]))
    note = ("PR worktree, no local branch" if e.get("pr") and not review else
            f"branch {e['branch']} was kept (deleting a branch is a locked action)")
    if review and e["branch"].startswith(T3_REVIEW_PREFIX):
        ahead = git_out(e["repo"], "rev-list", "--count", f"{e['base']}..{e['branch']}")
        if ahead == "0" and git_proc(e["repo"], "branch", "-D", e["branch"]).returncode == 0:
            note = f"review branch {e['branch']} deleted (no commits of its own)"
        else:
            note = f"review branch {e['branch']} was kept (it has commits of its own, or git refused)"
    reg["worktrees"] = [x for x in reg["worktrees"] if x is not e]
    save_registry(reg)
    folder = Path(e["path"]).parent
    if in_demand_folder(e) and folder.is_dir() and not any(path_inside(x["path"], folder) for x in reg["worktrees"]):
        children = list(folder.iterdir())
        if all(is_link(c) for c in children):  # only the worktree_link junctions are left: the demand folder goes
            for child in children:
                remove_link(child)  # removes the junction, never deletes through it
            folder.rmdir()
    task = Path(e["task_root"]) if e.get("layout") == "t3" and e.get("task_root") else None
    if task and task.is_dir() and not any(x.get("task_root") and norm_path(x["task_root"]) == norm_path(task)
                                          for x in reg["worktrees"]):
        for rel_link in e.get("outside_links", []):  # the task folder's worktree_link junctions, never through them
            link = Path(os.path.normpath(Path(e["path"]) / rel_link))
            if is_link(link) and path_inside(link, task):
                remove_link(link)
        prune_empty_dirs(task)  # T3's mirror folders and anchor, only the empty ones
    return {"ok": True, "path": e["path"], "branch": e["branch"], "note": note}


def in_demand_folder(e: dict) -> bool:
    """Worktree in the `<root>/<demand>/<folder>` layout (recorded in the registry); old ones are
    `<root>/<folder>/<demand>`."""
    return e.get("layout") == "demanda"


def wt_folder(e: dict) -> str:
    """The repository's folder in the worktree (e.g. `App.Front`), in every layout."""
    p = Path(e["path"])
    return p.name if e.get("layout") in ("demanda", "t3") else p.parent.name


BUILD_PRUNE_DIRS = ("bin", "obj")


def _entry_is_link(entry: os.DirEntry) -> bool:
    """True when `entry` is a symlink or Windows junction (never traverse or delete through it)."""
    if entry.is_symlink() or (hasattr(entry, "is_junction") and entry.is_junction()):
        return True
    try:
        st = entry.stat(follow_symlinks=False)
        return bool(getattr(st, "st_file_attributes", 0) & 0x400)
    except OSError:
        return True


def dir_size_bytes(folder: Path) -> int:
    """Real disk usage in bytes under `folder`, skipping symlinks and NTFS junctions."""
    if not folder.is_dir() or is_link(folder):
        return 0
    total = 0
    stack = [folder]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    if _entry_is_link(entry):
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        else:
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        pass
        except OSError:
            pass
    return total


def rmtree_no_links(folder: Path) -> None:
    """Recursively deletes `folder` without ever following or deleting through symlinks or junctions."""
    if is_link(folder):
        remove_link(folder)
        return
    if not folder.is_dir():
        return
    with os.scandir(folder) as it:
        for entry in it:
            p = Path(entry.path)
            if _entry_is_link(entry):
                remove_link(p)
            elif entry.is_dir(follow_symlinks=False):
                rmtree_no_links(p)
            else:
                try:
                    p.unlink()
                except PermissionError:
                    os.chmod(p, 0o666)
                    p.unlink()
    folder.rmdir()


def format_bytes(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} B" if unit == "B" else f"{value:.2f} {unit}"
        value /= 1024
    return f"{size} B"


def demand_age_days(demand_info: dict | None, entry: dict, now: datetime) -> int | None:
    if demand_info and demand_info.get("idle_days") is not None:
        return demand_info["idle_days"]
    raw = (demand_info or {}).get("updated") or entry.get("created_at")
    if not raw:
        return None
    try:
        return max(0, (now - datetime.fromisoformat(raw)).days)
    except (TypeError, ValueError):
        return None


def prune_build_artifacts(entry: dict, dry_run: bool = False) -> dict:
    """Removes untracked, gitignored `bin/` and `obj/` folders inside a worktree without crossing junctions."""
    wt = Path(entry["path"])
    if not wt.is_dir():
        return {"pruned_dirs": [], "freed_bytes": 0}
    pruned_dirs: list[str] = []
    freed_bytes = 0
    stack = [wt]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                entries = list(it)
        except OSError:
            continue
        for sub in entries:
            if _entry_is_link(sub) or not sub.is_dir(follow_symlinks=False):
                continue
            if sub.name == ".git":
                continue
            d = Path(sub.path)
            if sub.name.lower() in BUILD_PRUNE_DIRS:
                rel_dir = d.relative_to(wt).as_posix()
                tracked = git_proc(wt, "ls-files", "-z", "--", rel_dir)
                status = git_proc(wt, "status", "--porcelain", "--untracked-files=all", "--", rel_dir)
                if (tracked.returncode == 0 and not tracked.stdout
                        and status.returncode == 0 and not status.stdout.strip()):
                    sz = dir_size_bytes(d)
                    if not dry_run:
                        rmtree_no_links(d)
                    pruned_dirs.append(rel_dir)
                    freed_bytes += sz
            else:
                stack.append(d)
    return {"pruned_dirs": sorted(pruned_dirs), "freed_bytes": freed_bytes}


def worktree_cleanup(cfg: dict | None = None, closed: bool = False, older_than: int | None = None,
                     prune_build: bool = False, dry_run: bool = False) -> dict:
    """Drops orphan registry entries (folder gone) and, optionally, removes clean worktrees of closed demands
    (`closed=True`) or prunes untracked/gitignored build folders (`prune_build=True`)."""
    if older_than is not None and older_than < 0:
        return {"ok": False, "error": "--older-than must be >= 0"}
    if older_than is not None and not closed and not prune_build:
        return {"ok": False, "error": "--older-than requires --closed or --prune-build"}

    reg = load_registry()
    gone = [e for e in reg["worktrees"] if not Path(e["path"]).is_dir()]
    if not dry_run and gone:
        for repo in {e["repo"] for e in gone}:
            git_proc(repo, "worktree", "prune")
        reg["worktrees"] = [e for e in reg["worktrees"] if Path(e["path"]).is_dir()]
        save_registry(reg)

    removed_closed: list[dict] = []
    skipped_closed: list[dict] = []
    pruned_build: list[dict] = []

    if closed or prune_build:
        cfg = cfg or load_config() or default_config()
        ctx = load_context(cfg, Report(quiet=True))
        ctx_name = ctx["name"] if ctx else None
        demands_by_id = {d["id"]: d for d in demand_list(cfg)}
        min_days = 0 if older_than is None else older_than
        now = datetime.now()

        if closed:
            for e in list(reg["worktrees"]):
                if e.get("status", "active") != "active" or not Path(e["path"]).is_dir():
                    continue
                if e.get("context") != ctx_name:
                    continue
                d = demands_by_id.get(e["demand"])
                if not d or d.get("status") not in CLOSED_STATUS:
                    continue
                age = demand_age_days(d, e, now)
                if min_days > 0 and (age is None or age < min_days):
                    reason = (f"closed {age} day(s) ago (< {min_days})"
                              if age is not None else f"unknown close age (< {min_days} days)")
                    skipped_closed.append({"demand": e["demand"], "path": e["path"], "status": d.get("status"),
                                           "age_days": age, "reason": reason})
                    continue
                st = worktree_state(e)
                review = bool(e.get("review"))
                reason = ""
                if st.get("error"):
                    reason = st["error"]
                elif st.get("dirty") and not (review and review_clean(e)):
                    reason = "has uncommitted changes" + (" beyond the PR" if review else "")
                elif st.get("ahead") and not st.get("published"):
                    reason = f"branch {e['branch']} has {st['ahead']} unpublished commit(s)"
                if reason:
                    skipped_closed.append({"demand": e["demand"], "path": e["path"], "status": d.get("status"),
                                           "age_days": age, "reason": reason})
                    continue
                size = dir_size_bytes(Path(e["path"]))
                if dry_run:
                    removed_closed.append({"demand": e["demand"], "path": e["path"], "branch": e["branch"],
                                           "status": d.get("status"), "age_days": age, "bytes": size,
                                           "note": "would remove"})
                else:
                    res = worktree_remove(e["path"], cfg=cfg)
                    if res["ok"]:
                        removed_closed.append({"demand": e["demand"], "path": e["path"], "branch": e["branch"],
                                               "status": d.get("status"), "age_days": age, "bytes": size,
                                               "note": res["note"]})
                    else:
                        skipped_closed.append({"demand": e["demand"], "path": e["path"], "status": d.get("status"),
                                               "age_days": age, "reason": res["error"]})

        if prune_build:
            reg_now = reg if dry_run else load_registry()
            removed_paths = {norm_path(x["path"]) for x in removed_closed}
            for e in reg_now["worktrees"]:
                if e.get("status", "active") != "active" or not Path(e["path"]).is_dir():
                    continue
                if e.get("context") != ctx_name or norm_path(e["path"]) in removed_paths:
                    continue
                d = demands_by_id.get(e["demand"])
                age = demand_age_days(d, e, now)
                if min_days > 0 and (age is None or age < min_days):
                    continue
                pr = prune_build_artifacts(e, dry_run=dry_run)
                if pr["pruned_dirs"]:
                    pruned_build.append({"demand": e["demand"], "path": e["path"],
                                         "dirs": pr["pruned_dirs"], "bytes": pr["freed_bytes"]})

    freed_bytes = sum(x["bytes"] for x in removed_closed) + sum(x["bytes"] for x in pruned_build)
    return {"ok": True, "dry_run": dry_run, "removed_from_registry": [e["path"] for e in gone],
            "removed_closed": removed_closed, "skipped_closed": skipped_closed,
            "pruned_build": pruned_build, "freed_bytes": freed_bytes}


def worktree_t3_launch(cfg: dict, demand: str, repos: list[str], mode: str = "", slug: str = "", base: str = "",
                       base_for: list[str] | None = None, pr: str = "", project_id: str = "") -> dict:
    """T3 Code: the `t3_thread_launch` payload that opens the demand in its own thread, on worktrees T3 creates (they
    show in its diff panel). Branch and base come from the same rules as `worktree create`; T3 takes one baseRef per
    launch, so a repository with another base (`--base-for <repo>=<base>`) is re-pointed by `worktree adopt`."""
    ctx = load_context(cfg, Report(quiet=True))
    demand = demand.strip().lower()
    if not DEMAND_RE.match(demand):
        return {"ok": False, "error": f"invalid demand id {demand!r} (use lowercase letters, numbers and -)"}
    pr = str(pr or "").strip().lstrip("#")
    if pr and not pr.isdigit():
        return {"ok": False, "error": f"invalid PR number {pr!r}"}
    mode = (mode or ("pr-review" if pr else "go")).strip().lower()
    if mode not in ("go", "fix", "pr-review"):
        return {"ok": False, "error": f"--mode {mode!r}: t3-launch is for the code modes (go, fix, pr-review)"}
    overrides: dict[str, str] = {}
    for item in base_for or []:
        name, sep, value = item.partition("=")
        if not sep or not name.strip() or not value.strip():
            return {"ok": False, "error": f"invalid --base-for {item!r} (use <repository folder>=<base>)"}
        overrides[name.strip().lower()] = value.strip()
    data, warning, kind = load_demand(ctx, demand)
    if kind == "context":
        return {"ok": False, "error": warning}
    data = data or {"id": demand, "context": ctx["name"] if ctx else None, "status": "active", "repos": []}
    if t3_here(demand, data):
        return {"ok": True, "demand": demand, "already_here": True}
    thread = data.get("t3_thread") or {}
    if thread.get("link") and thread.get("id") != os.environ.get("T3CODE_THREAD_ID"):
        return {"ok": True, "demand": demand, "already_here": False, "existing_thread": thread["link"]}
    if mode != "pr-review" and any(e["demand"] == demand and e.get("status") == "active" and e.get("layout") != "t3"
                                   and not e.get("pr") and Path(e["path"]).is_dir()
                                   for e in load_registry()["worktrees"]):
        return {"ok": True, "demand": demand, "already_here": False, "t3_migrate": True}
    mains: list[Path] = []
    for r in repos:
        info = repo_info(r)
        if info is None:
            return {"ok": False, "error": f"{r} is not a Git repository"}
        if norm_path(info["main"]) not in {norm_path(m) for m in mains}:
            mains.append(Path(info["main"]))
    if not mains:
        return {"ok": False, "error": "pass at least one --repo"}
    warnings: list[str] = []
    planned: list[dict] = []
    branch = f"{T3_REVIEW_PREFIX}pr-{pr}" if pr else ""
    for main in mains:
        wanted = overrides.get(main.name.lower(), base)
        if pr:
            if git_out(main, "remote") and git_proc(main, "fetch", "-q", "origin").returncode != 0:
                warnings.append(f"{main.name}: git fetch origin failed; the base may be outdated")
            rbase = wanted or default_base(main)
            if git_proc(main, "rev-parse", "--verify", "-q", f"{rbase}^{{commit}}").returncode != 0:
                return {"ok": False, "error": f"base {rbase!r} does not exist in {main.as_posix()}"}
        else:
            branch, rbase, error = plan_branch_base(ctx, main, demand, slug, wanted, warnings)
            if error:
                return {"ok": False, "error": error}
        planned.append({"repo": main.as_posix(), "base": rbase})
    launch_base = planned[0]["base"]
    for item in planned:
        item["repoint"] = item["base"] != launch_base
    out = t3_launch_payload(cfg, ctx, data, mode, branch, launch_base, launch_base.startswith("origin/"), mains, pr,
                            project_id)
    if not out["ok"]:
        return out
    data["t3_launch"] = {"mode": mode, "branch": branch, "base": launch_base, "repos": planned,
                         **({"pr": pr} if pr else {}), "at": datetime.now().isoformat(timespec="seconds")}
    data["updated"] = data["t3_launch"]["at"]
    write_json_atomic(demand_path(ctx, demand), data)
    return {**out, "demand": demand, "branch": branch, "base": launch_base, "repos": planned, "warnings": warnings}


def t3_launch_payload(cfg: dict, ctx: dict | None, data: dict, mode: str, branch: str, base_ref: str,
                      from_origin: bool, mains: list[Path], pr: str = "", project_id: str = "") -> dict:
    """The `t3_thread_launch` JSON: the context project, the demand's title, one worktree per repository on `branch`
    from `base_ref`, and a first message whose steps bind the session and adopt the worktrees (a slash command inside
    a launched message arrives as plain text)."""
    demand = data["id"]
    project = t3_context_project(cfg, ctx, extra=mains) if ctx else {"ok": True, "needs_mcp": True}
    if not project.get("ok"):
        return {"ok": False, "error": f"T3 project: {project.get('error')}"}
    pid = project_id or project.get("project_id") or ""
    title = data.get("title") or ""
    aidw = f'python "{(ROOT / "aidw.py").as_posix()}"'
    chat = detect_host(cfg)[1]
    command = f"$aidw {mode} {demand}" if chat == "codex" else f"/{plugin_name(ctx)} {mode} {demand}"
    steps = ([] if chat == "codex" else [f"run `{aidw} session bind --demand {demand} --mode {mode}`"]) + [
        f"run `{aidw} worktree adopt --demand {demand}" + (f" --pr {pr}" if pr else "") + "`",
        f"continue `{command}` from the current step recorded in the demand folder "
        f"({demand_path(ctx, demand).parent.as_posix()})."]
    message = "\n".join([
        f"AiDW demand {demand}" + (f" ({title})" if title else "") + ", continued in this thread on its own T3 "
        "worktrees. A slash command inside this first message arrives as plain text, so do these steps first:",
        *(f"{i}) {s}" for i, s in enumerate(steps, 1))])
    payload = {"projectId": pid or "<projectId of the context project>",
               "title": f"{demand} · {short(title, 60)}" if title else demand,
               "workspaceStrategy": {"type": "worktree", "branch": branch, "baseRef": base_ref,
                                     "startFromOrigin": from_origin,
                                     "repositories": [{"path": os.path.normpath(str(m))} for m in mains]},
               "message": message}
    return {"ok": True, "already_here": t3_here(demand, data), "project": project, "needs_project_id": not pid,
            "tool": "mcp__t3-code__t3_thread_launch", "launch": payload}


MIGRATIONS_DIR = ROOT / "state" / "migrations"  # outside every git repository (state/ is ignored)


def changed_files(path: Path | str, links: list[str] | tuple = ()) -> list[str]:
    """Every changed path of the working tree (tracked and untracked, one per file), sorted; the dependency junctions
    (`links`) do not count."""
    out = subprocess.run(["git", "-C", str(path), "status", "--porcelain", "-z", "--untracked-files=all"],
                         capture_output=True, timeout=600).stdout.decode("utf-8", errors="replace")
    files: list[str] = []
    items = out.split("\0")
    i = 0
    while i < len(items):
        item = items[i]
        i += 1
        if len(item) < 4:
            continue
        name = item[3:]
        if not any(name.rstrip("/") == l or name.startswith(l + "/") for l in links):
            files.append(name)
        if item[0] in "RC":
            i += 1  # the rename's source comes next
    return sorted(files)


def migration_backup(e: dict, folder: Path) -> tuple[dict | None, str]:
    """Saves everything of an old worktree that is not in its commits: `git diff HEAD --binary` (staged and unstaged)
    and a copy of the untracked files, plus branch and HEAD. Verified before anything is touched."""
    path = Path(e["path"])
    head = git_out(path, "rev-parse", "HEAD")
    branch = git_out(path, "rev-parse", "--abbrev-ref", "HEAD") or ""
    if not head or branch in ("", "HEAD"):
        return None, f"{path.as_posix()} is not on a branch (HEAD {head or '?'}); not migrated"
    folder.mkdir(parents=True, exist_ok=True)
    diff = subprocess.run(["git", "-C", str(path), "diff", "HEAD", "--binary"], capture_output=True, timeout=600)
    if diff.returncode != 0:
        return None, f"git diff failed in {path.as_posix()}: {diff.stderr.decode(errors='replace')[-200:]}"
    (folder / "changes.patch").write_bytes(diff.stdout)
    links = [Path(n) for n in e.get("links", [])]
    raw = subprocess.run(["git", "-C", str(path), "ls-files", "--others", "--exclude-standard", "-z"],
                         capture_output=True, timeout=600).stdout.decode("utf-8", errors="replace")
    untracked = [u for u in raw.split("\0") if u and not any(Path(u) == l or l in Path(u).parents for l in links)]
    for rel_file in untracked:
        src, dst = path / rel_file, folder / "untracked" / rel_file
        if src.is_file() and not is_link(src):
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    files = changed_files(path, e.get("links", []))
    manifest = {"repo": e["repo"], "old_path": e["path"], "folder": wt_folder(e), "branch": branch, "head": head,
                "links": list(e.get("links", [])),
                "base": e.get("base"), "backup": folder.as_posix(), "untracked": untracked, "files": files,
                "patch_bytes": len(diff.stdout), "status": "pending"}
    copied = all((folder / "untracked" / u).is_file() for u in untracked if (path / u).is_file())
    if files and not (diff.stdout or untracked):
        return None, f"backup of {path.as_posix()} came out empty while the worktree has changes; nothing was touched"
    if not copied:
        return None, f"could not copy every untracked file of {path.as_posix()}; nothing was touched"
    write_json_atomic(folder / "manifest.json", manifest)
    return manifest, ""


def common_git_ref(mains: list[Path], candidates: list[str]) -> str:
    """First ref in `candidates` that resolves to a commit in every repository in `mains` (falls back to `HEAD`)."""
    seen: set[str] = set()
    for ref in [*candidates, "HEAD"]:
        if not ref or ref in seen:
            continue
        seen.add(ref)
        if all(git_proc(m, "rev-parse", "--verify", "-q", f"{ref}^{{commit}}").returncode == 0 for m in mains):
            return ref
    return "HEAD"


def worktree_t3_migrate(cfg: dict, demand: str, mode: str = "go", project_id: str = "") -> dict:
    """T3 Code: moves an in-progress demand (AiDW worktrees) to its own T3 thread without losing anything. Backs up
    each old worktree (uncommitted changes + untracked files, branch and HEAD) in state/migrations/, verifies it,
    detaches the old worktree so its branch is free, and returns the `t3_thread_launch` payload on that branch (when
    repositories have distinct branches, T3 launches from a shared base ref and `adopt` checks out each repository's own
    branch before restoring changes). `worktree adopt` removes old worktrees only after restoring. Idempotent."""
    ctx = load_context(cfg, Report(quiet=True))
    demand = demand.strip().lower()
    if not DEMAND_RE.match(demand):
        return {"ok": False, "error": f"invalid demand id {demand!r} (use lowercase letters, numbers and -)"}
    mode = (mode or "go").strip().lower()
    if mode not in ("go", "fix"):
        return {"ok": False, "error": f"--mode {mode!r}: t3-migrate resumes go or fix"}
    data, warning, kind = load_demand(ctx, demand)
    if kind == "context":
        return {"ok": False, "error": warning}
    if not data:
        return {"ok": False, "error": f"demand {demand!r} has no demand.json"}
    mig = data.get("t3_migration") or {}
    warnings: list[str] = []
    if mig.get("status") == "pending":
        repos = mig["repos"]
    else:
        olds = [e for e in load_registry()["worktrees"] if e["demand"] == demand and e.get("status") == "active"
                and e.get("layout") != "t3" and not e.get("pr") and Path(e["path"]).is_dir()]
        if not olds:
            return {"ok": False, "error": f"demand {demand} has no AiDW worktree to migrate (only `layout: t3` or PR "
                                          "worktrees, or none)"}
        branches = [git_out(e["path"], "rev-parse", "--abbrev-ref", "HEAD") for e in olds]
        if any(not b or b == "HEAD" for b in branches):
            return {"ok": False, "error": f"one or more worktrees of {demand} are detached (not on a branch); check "
                                          "git status before migrating"}
        folder = MIGRATIONS_DIR / demand / datetime.now().strftime("%Y%m%d-%H%M%S")
        repos = []
        for e in olds:
            manifest, error = migration_backup(e, folder / wt_folder(e))
            if manifest is None:
                return {"ok": False, "error": error, "backup": folder.as_posix(), "migrated_so_far": []}
            repos.append(manifest)
        launch_branch = repos[0]["branch"]
        multi_branch = len({m["branch"] for m in repos}) > 1
        mains_list = [Path(m["repo"]) for m in repos]
        if multi_branch:
            base_ref = common_git_ref(
                mains_list,
                [repos[0].get("base") or "", *[m.get("base") or "" for m in repos], default_base(mains_list[0])])
            for m in repos:
                m["had_launch_branch"] = (
                    git_proc(m["repo"], "show-ref", "--verify", "--quiet", f"refs/heads/{launch_branch}").returncode == 0
                )
                m["base_ref_sha"] = git_out(m["repo"], "rev-parse", f"{base_ref}^{{commit}}") or ""
        else:
            base_ref = launch_branch
        for m in repos:  # only after every backup is verified: free the branch
            proc = git_proc(m["old_path"], "checkout", "-q", "--detach")
            if proc.returncode != 0:
                for done in repos:
                    git_proc(done["old_path"], "checkout", "-q", done["branch"])
                return {"ok": False, "error": f"git checkout --detach failed in {m['old_path']}: "
                                              f"{(proc.stderr or proc.stdout).strip()[-200:]}; every old worktree is "
                                              "back on its branch", "backup": folder.as_posix()}
        mig = {"status": "pending", "mode": mode, "branch": launch_branch, "base_ref": base_ref,
               "multi_branch": multi_branch, "backup": folder.as_posix(),
               "repos": repos, "at": datetime.now().isoformat(timespec="seconds")}
        data["t3_migration"] = mig
        data["t3_launch"] = {"mode": mode, "branch": mig["branch"], "base": repos[0].get("base") or "",
                             "repos": [{"repo": m["repo"], "base": m.get("base") or "", "repoint": False}
                                       for m in repos], "at": mig["at"]}
        data["updated"] = mig["at"]
        write_json_atomic(demand_path(ctx, demand), data)
    mains = [Path(m["repo"]) for m in repos]
    base_ref = mig.get("base_ref") or mig["branch"]
    # T3 with an existing branch creates `<branch>-2` on the same commit (verified live); adopt takes the branch back
    out = t3_launch_payload(cfg, ctx, data, mode, mig["branch"], base_ref, False, mains, "", project_id)
    if not out["ok"]:
        return out
    return {**out, "demand": demand, "branch": mig["branch"], "backup": mig["backup"],
            "repos": [{k: m[k] for k in ("repo", "old_path", "branch", "head", "files")} for m in repos],
            "warnings": warnings}


def t3_take_back_branch(wt: Path, branch: str, m: dict, mig: dict | None = None) -> str:
    """T3 never reuses an existing branch: for `feature/x` it creates `feature/x-2` on the same commit (verified
    live), or `launch_branch` when another repository did not have it yet in a multi-branch migration. When the fresh
    T3 worktree is clean on that expected temporary branch with no commits of its own, it switches back to `m['branch']`
    (free, because t3-migrate detached the old worktree) and deletes the temporary copy. Returns `m['branch']` or ""."""
    if git_out(wt, "status", "--porcelain"):
        return ""
    multi = bool((mig or {}).get("multi_branch"))
    launch_branch = (mig or {}).get("branch") or m["branch"]
    if multi:
        is_copy = bool(re.fullmatch(re.escape(launch_branch) + r"-\d+", branch or ""))
        is_temp_launch = (branch == launch_branch and not m.get("had_launch_branch"))
        if not (is_copy or is_temp_launch):
            return ""
    elif not re.fullmatch(re.escape(m["branch"]) + r"-\d+", branch or ""):
        return ""
    wt_head = git_out(wt, "rev-parse", "HEAD")
    if not wt_head:
        return ""
    if multi:
        base_sha = m.get("base_ref_sha") or ""
        refs = (git_out(wt, "for-each-ref", "--contains", wt_head, "--format=%(refname)", "refs/heads",
                        "refs/remotes") or "").split()
        known = (wt_head == m["head"] or (base_sha and wt_head == base_sha)
                 or any(r != f"refs/heads/{branch}" for r in refs))
        if not known:
            return ""
    elif wt_head != m["head"]:
        return ""
    if git_out(wt, "rev-parse", f"refs/heads/{m['branch']}^{{commit}}") != m["head"]:
        return ""
    if git_proc(wt, "checkout", "-q", m["branch"]).returncode != 0:
        return ""
    if branch != m["branch"]:
        git_proc(wt, "branch", "-D", branch)  # fresh T3 branch with zero unique commits: nothing is lost
    return m["branch"]


def migration_restore(wt: Path, m: dict) -> str:
    """Applies a migration backup to the new T3 worktree; returns an error, or "" when its changes match the backup."""
    branch = git_out(wt, "rev-parse", "--abbrev-ref", "HEAD")
    head = git_out(wt, "rev-parse", "HEAD")
    if branch != m["branch"] or head != m["head"]:
        return (f"the T3 worktree is on {branch} {str(head)[:8]}, not on {m['branch']} {m['head'][:8]} as the old "
                "worktree was")
    current = changed_files(wt, m.get("links", []))
    if current == m["files"]:
        return ""  # already restored (adopt run again)
    if current:
        return f"the T3 worktree already has other changes ({', '.join(current[:5])}); nothing was applied"
    patch = Path(m["backup"]) / "changes.patch"
    if m.get("patch_bytes"):
        proc = git_proc(wt, "apply", "--binary", str(patch))
        if proc.returncode != 0:
            return f"git apply failed: {(proc.stderr or proc.stdout).strip()[-300:]}"
    for rel_file in m.get("untracked", []):
        src, dst = Path(m["backup"]) / "untracked" / rel_file, wt / rel_file
        if src.is_file():
            if dst.exists():
                return f"{dst.as_posix()} already exists in the T3 worktree; the untracked copy was not restored"
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    after = changed_files(wt, m.get("links", []))
    if after != m["files"]:
        return (f"after restoring, the changed files differ from the backup (missing "
                f"{sorted(set(m['files']) - set(after))[:5]}, extra {sorted(set(after) - set(m['files']))[:5]})")
    return ""


def pr_squash(path: Path, main: Path, pr: str) -> tuple[dict | None, str]:
    """Brings the PR into the fresh review worktree as pending changes (`merge --squash --no-commit`), so the panel
    shows exactly its diff. On conflict, the worktree goes back to its base (nothing of the PR stays)."""
    fetched, error = fetch_pr(main, pr)
    if fetched is None:
        return None, error
    proc = git_proc(path, "merge", "--squash", "--no-commit", pr_ref(pr))
    if proc.returncode != 0:
        git_proc(path, "merge", "--abort")
        git_proc(path, "reset", "-q", "--hard", "HEAD")
        return None, f"the PR does not apply cleanly on the review branch ({(proc.stderr or proc.stdout).strip()[-200:]})"
    return fetched, ""


def worktree_adopt(cfg: dict, demand: str, pr: str = "", path: str = "") -> dict:
    """In the demand's T3 thread: registers the worktrees T3 created in its task folder (layout `t3`), with the
    dependency junctions and demand.json as `worktree create` does; re-points a fresh repository to its own base;
    with `pr`, brings the PR in as pending changes. Records the T3 thread. Idempotent."""
    ctx = load_context(cfg, Report(quiet=True))
    demand = demand.strip().lower()
    if not DEMAND_RE.match(demand):
        return {"ok": False, "error": f"invalid demand id {demand!r} (use lowercase letters, numbers and -)"}
    pr = str(pr or "").strip().lstrip("#")
    if pr and not pr.isdigit():
        return {"ok": False, "error": f"invalid PR number {pr!r}"}
    start = Path(path or os.getcwd()).resolve()
    task = t3_task_root(start)
    if task is None:
        return {"ok": False, "error": f"{start.as_posix()} is not inside a T3 task folder (`<worktree location>/"
                                      "workspace/<task>`); run adopt in the demand's T3 thread, or pass --path"}
    data, warning, kind = load_demand(ctx, demand)
    if kind == "context":
        return {"ok": False, "error": warning}
    data = data or {"id": demand, "context": ctx["name"] if ctx else None, "status": "active", "repos": []}
    launch = data.get("t3_launch") or {}
    pr = pr or str(launch.get("pr") or "")
    mig = data.get("t3_migration") if (data.get("t3_migration") or {}).get("status") == "pending" else None
    warnings: list[str] = []
    adopted: list[dict] = []
    fallbacks: list[dict] = []
    migrated: list[str] = []
    for wt in t3_repo_worktrees(task):
        info = repo_info(wt)
        if not info or not info["is_worktree"]:
            continue
        main = Path(info["main"])
        reg = load_registry()
        old = next((e for e in reg["worktrees"] if norm_path(e["path"]) == norm_path(wt)), None)
        if old and old["demand"] != demand:
            warnings.append(f"{wt.as_posix()} is registered to demand {old['demand']}; skipped")
            continue
        planned = next((r for r in launch.get("repos", []) if norm_path(r["repo"]) == norm_path(main)), {})
        base = planned.get("base") or launch.get("base") or default_base(main)
        branch = info["branch"]
        entry_pr: dict = {}
        m = next((x for x in (mig or {}).get("repos", []) if norm_path(x["repo"]) == norm_path(main)
                  and x.get("status") == "pending"), None)
        if m and (branch != m["branch"] or git_out(wt, "rev-parse", "HEAD") != m["head"]):
            branch = t3_take_back_branch(wt, branch, m, mig) or branch
        if m:
            error = migration_restore(wt, m)
            if error:
                return migration_failed(cfg, ctx, demand, m, wt, error, adopted)
            base = m.get("base") or base
        clean = not git_out(wt, "status", "--porcelain")
        if pr:
            if old and old.get("pr") == pr:
                entry_pr = {k: old[k] for k in ("pr", "head", "source") if k in old}
            elif not clean:
                return {"ok": False, "error": f"{wt.as_posix()} has local changes; the PR goes only into a fresh "
                                              "review worktree"}
            else:
                fetched, error = pr_squash(wt, main, pr)
                if fetched is None:
                    fb = worktree_create(cfg, main.as_posix(), demand, pr=pr)
                    warnings.append(f"{main.name}: {error}; fell back to the AiDW PR worktree "
                                    f"{fb.get('path', '')} (detached, not in the T3 panel)" if fb.get("ok") else
                                    f"{main.name}: {error}; the AiDW PR worktree also failed: {fb.get('error')}")
                    fallbacks.append(fb)
                    continue
                entry_pr = {"pr": pr, "head": fetched["head"], "source": fetched["source"]}
                base = base if git_proc(main, "rev-parse", "--verify", "-q", base).returncode == 0 else fetched["base"]
        elif planned.get("repoint") and clean and \
                git_proc(wt, "merge-base", "--is-ancestor", base, "HEAD").returncode != 0:
            # fresh: HEAD has no commit of its own (another branch or a remote ref already contains it)
            refs = (git_out(wt, "for-each-ref", "--contains", "HEAD", "--format=%(refname)", "refs/heads",
                            "refs/remotes") or "").split()
            if not [r for r in refs if r != f"refs/heads/{branch}"]:
                warnings.append(f"{main.name}: has commits of its own; not re-pointed to {base}")
            else:
                proc = git_proc(wt, "checkout", "-q", "-B", branch, base)
                if proc.returncode != 0:
                    warnings.append(f"{main.name}: re-point to {base} failed: {(proc.stderr or proc.stdout).strip()[-200:]}")
        links = list(old.get("links", [])) if old else []
        try:
            make_dep_links(ctx, main, wt, links)
        except (OSError, subprocess.CalledProcessError) as exc:
            warnings.append(f"{main.name}: failed to create a dependency junction ({exc})")
        system = system_for(ctx, main.as_posix())
        outside = link_outside(cfg, ctx, system, main, wt, warnings)
        entry = {"demand": demand, "repo": main.as_posix(), "path": wt.as_posix(), "branch": branch, "base": base,
                 "links": links, "outside_links": outside, "status": "active",
                 "context": ctx["name"] if ctx else None, "system": system, "layout": "t3",
                 "task_root": task.as_posix(),
                 "created_at": (old or {}).get("created_at") or datetime.now().isoformat(timespec="seconds"),
                 **entry_pr, **({"review": True} if entry_pr else {})}
        reg["worktrees"] = [x for x in reg["worktrees"] if x is not old] + [entry]
        save_registry(reg)
        keys = ("repo", "path", "branch", "base", "system") + (("pr", "head", "source") if entry_pr else ())
        update_demand_file(ctx, demand, {k: entry[k] for k in keys})
        adopted.append(entry)
        if m:  # the changes are safe in the T3 worktree: only now the old worktree goes (junctions first)
            old_e = next((x for x in load_registry()["worktrees"] if norm_path(x["path"]) == norm_path(m["old_path"])),
                         None)
            res = worktree_remove(m["old_path"], cfg=cfg, migrated=True) if old_e else {"ok": True}
            if not res["ok"]:
                warnings.append(f"{main.name}: restored in the T3 worktree, but the old worktree {m['old_path']} was "
                                f"not removed: {res['error']} (the backup stays in {m['backup']})")
            m["status"] = "done"
            migrated.append(m["old_path"])
            dm, _, _ = load_demand(ctx, demand)
            dm["t3_migration"] = mig
            write_json_atomic(demand_path(ctx, demand), dm)
    if not adopted and not fallbacks:
        return {"ok": False, "error": f"no repository worktree in the T3 task folder {task.as_posix()}"}
    data, _, _ = load_demand(ctx, demand)
    data = data or {"id": demand, "context": ctx["name"] if ctx else None, "status": "active", "repos": []}
    if mig:
        left = [x["old_path"] for x in mig["repos"] if x.get("status") == "pending"]
        if left:
            warnings.append(f"migration still pending for {', '.join(left)}: add that repository in the T3 panel "
                            "(\"Other repositories…\") and run adopt again")
        else:
            mig["status"] = "done"
        data["t3_migration"] = mig
        write_json_atomic(demand_path(ctx, demand), data)
    thread = os.environ.get("T3CODE_THREAD_ID") or ""
    if thread:
        data["t3_thread"] = {"id": thread, "link": t3_thread_link(thread), "task_root": task.as_posix()}
        write_json_atomic(demand_path(ctx, demand), data)
    return {"ok": True, "task_root": task.as_posix(), "worktrees": adopted, "fallbacks": fallbacks,
            "migrated": migrated, "t3_thread": data.get("t3_thread"), "warnings": warnings}


def migration_failed(cfg: dict, ctx: dict | None, demand: str, m: dict, wt: Path, error: str,
                     adopted: list) -> dict:
    """A migration step failed: nothing is removed. The old worktree stays usable — back on its branch when the new
    one never got it — and the backup stays where it is."""
    restored = ""
    if git_out(wt, "rev-parse", "--abbrev-ref", "HEAD") != m["branch"]:
        proc = git_proc(m["old_path"], "checkout", "-q", m["branch"])
        restored = (f"; the old worktree is back on {m['branch']}" if proc.returncode == 0 else
                    f"; re-checkout of {m['branch']} in the old worktree failed: "
                    f"{(proc.stderr or proc.stdout).strip()[-200:]}")
    return {"ok": False, "error": f"migration of {m['old_path']} stopped: {error}{restored}. Nothing was removed; "
                                  f"the backup is in {m['backup']}", "old_path": m["old_path"],
            "backup": m["backup"], "worktrees": adopted}


def project_detect(cfg: dict, path: str) -> dict:
    ctx = load_context(cfg, Report(quiet=True))
    info = repo_info(path)
    result = {"path": Path(path).resolve().as_posix(), "context": ctx["name"] if ctx else None, "git": bool(info)}
    reg = load_registry()
    if not info:  # the demand folder (`<root>/<demand>`) is not a repository: its worktrees are inside it
        inner = [e for e in reg["worktrees"] if e["status"] == "active" and in_demand_folder(e)
                 and path_inside(path, Path(e["path"]).parent)]
        if inner:
            result.update(demand=inner[0]["demand"], demand_folder=Path(inner[0]["path"]).parent.as_posix(),
                          worktrees=[{"folder": wt_folder(e), "path": e["path"], "branch": e["branch"]}
                                     for e in inner if e["demand"] == inner[0]["demand"]])
        return result
    active = [e for e in reg["worktrees"] if norm_path(e["repo"]) == norm_path(info["main"]) and e["status"] == "active"]
    here = [e for e in active if path_inside(path, e["path"])]
    result.update(info, system=system_for(ctx, info["main"]),
                  demand=here[0]["demand"] if here else None,
                  active_demands=[{"demand": e["demand"], "path": e["path"], "branch": e["branch"]} for e in active])
    return result


def worktree_hook_create() -> int:
    """WorktreeCreate hook (EnterWorktree / claude --worktree): prints the path of the demand's worktree."""
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8"))  # UTF-8, not the console code page
    except (json.JSONDecodeError, UnicodeDecodeError):
        print("AiDW: invalid input in the WorktreeCreate hook", file=sys.stderr)
        return 1
    raw = str(data.get("name") or "")
    cwd = str(data.get("cwd") or os.getcwd())
    reg = load_registry()
    if "/" in raw:  # `<demand>/<repository folder>` (diff skill): that repository's worktree, from any folder
        demand, folder = (x.strip() for x in raw.split("/", 1))
        hits = [e for e in reg["worktrees"] if e["demand"] == slugify(demand) and e["status"] == "active"
                and Path(e["path"]).is_dir() and wt_folder(e).lower() == folder.lower()]
        if len(hits) != 1:
            print(f"AiDW: no active worktree of demand {demand} in folder {folder} "
                  "(`aidw.py worktree list`)", file=sys.stderr)
            return 1
        print(Path(hits[0]["path"]))
        return 0
    name = slugify(raw) or "sessao"
    same = [e for e in reg["worktrees"] if e["demand"] == name and e["status"] == "active" and Path(e["path"]).is_dir()]
    info = repo_info(cwd)
    here = [e for e in same if norm_path(e["repo"]) == norm_path(info["main"])] if info else same[:1]
    at_root = bool(info) and norm_path(info["main"]) == norm_path(ROOT)
    if at_root and not here and same:
        # chat opened at the AiDW root, which is never a demand repository: enter the worktree the demand already has
        # (with several, the first one created; the orchestrator reaches the others by absolute path). In another
        # repository, creating one is right (a demand with more than one repository, `claude --worktree <id>`).
        here = same[:1]
    same = here
    if len(same) == 1:  # created earlier by the orchestrator (`worktree create`): the session only enters it
        print(Path(same[0]["path"]))
        return 0
    cfg = load_config()
    if cfg is None:
        print("AiDW: aidw.config.toml not found", file=sys.stderr)
        return 1
    if at_root and demand_path(load_context(cfg, Report(quiet=True)), name).exists():
        print(f"AiDW: demand {name} has no worktree yet; create it with `worktree create --repo <repo> --demand "
              f"{name}` and call EnterWorktree again (the AiDW root is not a demand repository)", file=sys.stderr)
        return 1
    result = worktree_create(cfg, cwd, name)
    if not result["ok"]:
        print(f"AiDW: {result['error']}", file=sys.stderr)
        return 1
    print(Path(result["path"]))
    return 0


def worktree_command(cfg: dict, args: argparse.Namespace) -> int:
    action = args.wt_action
    if action == "hook-create":
        return worktree_hook_create()
    if action == "hook-remove":  # the worktree stays; removal goes through the `worktree remove` checks
        print("AiDW: worktree kept; remove it with `python aidw.py worktree remove <demand>`", file=sys.stderr)
        return 0
    if action == "create":
        result = worktree_create(cfg, args.repo, args.demand, args.slug or "", args.base or "", args.pr or "")
    elif action == "t3-launch":
        result = worktree_t3_launch(cfg, args.demand, args.repo or [], args.mode or "", args.slug or "",
                                    args.base or "", args.base_for, args.pr or "", args.project_id or "")
    elif action == "adopt":
        result = worktree_adopt(cfg, args.demand, args.pr or "", args.path or "")
    elif action == "t3-migrate":
        result = worktree_t3_migrate(cfg, args.demand, args.mode or "go", args.project_id or "")
    elif action == "remove":
        result = worktree_remove(args.target, args.repo, cfg=cfg)
    elif action == "cleanup":
        result = worktree_cleanup(cfg=cfg, closed=args.closed, older_than=args.older_than,
                                  prune_build=args.prune_build, dry_run=args.dry_run)
    elif action == "inspect":
        hits = find_worktree(load_registry(), args.target, args.repo)
        result = ({"ok": True, **hits[0], **worktree_state(hits[0])} if len(hits) == 1 else
                  {"ok": False, "error": "none or more than one worktree with that path/demand (use --repo)"})
    else:  # list
        result = {"ok": True, "worktrees": [{**e, "folder": wt_folder(e), **worktree_state(e)}
                                            for e in load_registry()["worktrees"]]}
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    if not result["ok"]:
        print(f"[error] {result['error']}")
        return 1
    if action == "create" and result.get("pr"):
        state = "created" if result["created"] else ("updated" if result.get("updated") else "already up to date")
        print(f"[ok]    PR {result['pr']} worktree {state}: {result['path']} (read-only, detached)")
        print(f"        merge {result['head'][:8]} = target {result['base'][:8]} + PR {result['source'][:8]}; "
              f"junctions: {', '.join(result['links'] + result.get('outside_links', [])) or 'none'}")
        for key, label in (("diff", "PR diff"), ("incremental_diff", "what changed since the review")):
            if result.get(key):
                print(f"        {label}: {result[key]}")
        for w in result.get("warnings", []):
            print(f"[warn]  {w}")
    elif action == "create":
        print(f"[ok]    worktree {'created' if result['created'] else 'already exists'}: {result['path']}")
        print(f"        branch {result['branch']} (base {result['base']}); junctions: "
              f"{', '.join(result['links'] + result.get('outside_links', [])) or 'none'}")
        for w in result.get("warnings", []):
            print(f"[warn]  {w}")
    elif action in ("t3-launch", "t3-migrate"):
        if action == "t3-migrate":
            print(f"[ok]    backup of the old worktrees in {result['backup']} (kept; never deleted automatically); "
                  f"they are detached, branch {result['branch']} is free")
            print("[info]  the launch reuses the existing branch as branch and baseRef: if T3 refuses it, adjust "
                  "workspaceStrategy and keep the branch")
        for w in result.get("warnings", []):
            print(f"[warn]  {w}")
        if result["already_here"]:
            print(f"[ok]    already_here: this thread is demand {result['demand']}'s T3 thread: no launch; run "
                  f"`worktree adopt --demand {result['demand']}` and continue here")
            return 0
        if result.get("existing_thread"):
            print(f"[ok]    existing_thread: demand {result['demand']} continues in {result['existing_thread']}; "
                  "give the user this link and stop here")
            return 0
        if result.get("t3_migrate"):
            print(f"[action] t3_migrate: demand {result['demand']} has AiDW worktrees from before; ask the user "
                  f"(even if this step changes no code) whether to run `worktree t3-migrate --demand "
                  f"{result['demand']}` (backup, then a T3 thread on the same branch)")
            return 0
        if result["project"].get("needs_mcp"):
            print(t3_project_action(result["project"]))
        print(f"[action] T3 Code: call {T3_LAUNCH_TOOL} with this JSON"
              + (" (put the context project's id in projectId)" if result["needs_project_id"] else "")
              + f": {json.dumps(result['launch'], ensure_ascii=False)}")
        print("        Then give the user the returned `link` and stop working on this demand in this chat.")
        for r in result["repos"]:
            if r["repoint"]:
                print(f"[info]  {Path(r['repo']).name} uses base {r['base']}: `worktree adopt` re-points it")
    elif action == "adopt":
        for path in result.get("migrated", []):
            print(f"[ok]    migrated: the changes of {path} are in the T3 worktree; the old worktree was removed")
        for e in result["worktrees"]:
            print(f"[ok]    adopted {e['path']} (branch {e['branch']}, base {e['base']}"
                  + (f", PR {e['pr']} as pending changes" if e.get("pr") else "") + "); junctions: "
                  f"{', '.join(e['links'] + e.get('outside_links', [])) or 'none'}")
        if (result.get("t3_thread") or {}).get("link"):
            print(f"        T3 thread: {result['t3_thread']['link']}")
        for w in result.get("warnings", []):
            print(f"[warn]  {w}")
    elif action == "remove":
        print(f"[ok]    removed {result['path']}; {result['note']}")
    elif action == "cleanup":
        tag = "[dry-run]" if result.get("dry_run") else "[ok]   "
        verb = "would remove" if result.get("dry_run") else "removed"
        print(f"{tag} {len(result['removed_from_registry'])} orphan worktree(s) "
              f"{'would be removed' if result.get('dry_run') else 'removed'} from the registry")
        for item in result.get("removed_closed", []):
            age = f"{item['age_days']}d" if item.get("age_days") is not None else "—"
            print(f"{tag} {verb} {item['demand']}: {item['path']} "
                  f"({item['status']}, {age}, {format_bytes(item['bytes'])}; {item['note']})")
        for item in result.get("skipped_closed", []):
            print(f"[skip]  {item['demand']}: {item['path']} — {item['reason']}")
        for item in result.get("pruned_build", []):
            action_word = "would prune" if result.get("dry_run") else "pruned"
            print(f"{tag} {action_word} build in {item['demand']}: {item['path']} "
                  f"({len(item['dirs'])} dir(s), {format_bytes(item['bytes'])})")
        if args.closed or args.prune_build:
            free_word = "would free" if result.get("dry_run") else "freed"
            n_dirs = sum(len(x["dirs"]) for x in result.get("pruned_build", []))
            print(f"{tag} {free_word} {format_bytes(result.get('freed_bytes', 0))} "
                  f"({len(result.get('removed_closed', []))} worktree(s), {n_dirs} build dir(s))")
    elif action == "inspect":
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        if not result["worktrees"]:
            print("No demand worktree registered.")
        for e in result["worktrees"]:
            if not e["exists"]:
                state = "orphan (folder gone — run `worktree cleanup`)"
            elif e.get("error"):
                state = e["error"]
            else:
                state = ("with changes" if e["dirty"] else "clean") + f", {e['ahead']} ahead of the base" + \
                        (" (published)" if e["ahead"] and e["published"] else "")
            print(f"  {e['demand']:<14} {e['path']:<50} {e['branch']:<40} {state}")
    return 0


# ---------------------------------------------------------------------------
# Demand: state to resume (aidw.py demand set / show / list)
# ---------------------------------------------------------------------------

DEMAND_STATUS = ("active", "paused", "done", "dropped")
CLOSED_STATUS = ("done", "dropped")  # `dropped`: abandoned or a test, closed without `/aidw:done` (no knowledge, no commit)
STALE_DAYS = 14  # `demand list --active`: an unfinished demand idle for longer goes to the "idle" group
# `demand list --active` groups, in display order
DEMAND_GROUPS = (("yours", "Your turn (in AiDW)"), ("outside", "Waiting outside AiDW (team, QA, UX)"),
                 ("paused", "Paused"), ("stale", "Idle for more than {days} days"))


def demand_set(cfg: dict, demand: str, step: str = "", status: str = "", title: str = "", note: str = "",
               summary: str = "", prs: list[str] | None = None,
               tasks: list[str] | None = None, loop: str | None = None, extra_steps: list[str] | None = None) -> dict:
    ctx = load_context(cfg, Report(quiet=True))
    demand = demand.strip().lower()
    if not DEMAND_RE.match(demand):
        return {"ok": False, "error": f"invalid demand id {demand!r} (use lowercase letters, digits and -)"}
    outside = [s["step"] for s in context_external_steps(ctx)]
    if step and step not in ACTIONS and step not in outside and step != "UNDERSTAND":
        return {"ok": False, "error": f"unknown step {step!r} (use UNDERSTAND, a NEXT ACTION action or an "
                                      "outside step of the context)"}
    for item in extra_steps or []:
        if item.lstrip("-") not in outside:
            return {"ok": False, "error": f"--extra-step {item!r}: not an outside step of the context "
                                          f"({', '.join(outside) or 'the context declares none'})"}
    if status and status not in DEMAND_STATUS:
        return {"ok": False, "error": f"invalid status {status!r} (use {', '.join(DEMAND_STATUS)})"}
    if summary and len(summary.splitlines()) > 4:
        return {"ok": False, "error": "the summary has at most 4 lines"}
    pr_map: dict[str, str] = {}
    for item in prs or []:
        repo, sep, number = item.partition("=")
        if not sep or not repo.strip() or not number.strip().isdigit():
            return {"ok": False, "error": f"invalid --pr {item!r} (use <repository>=<number>)"}
        pr_map[repo.strip().lower()] = number.strip()
    task_map: dict[str, str] = {}
    for item in tasks or []:
        ticket, sep, number = item.partition("=")
        if not sep or not ticket.strip() or not number.strip().lstrip("#").isdigit():
            return {"ok": False, "error": f"invalid --task {item!r} (use <ticket>=<work item id>)"}
        task_map[ticket.strip()] = number.strip().lstrip("#")
    data, warning, kind = load_demand(ctx, demand)
    if kind == "context":
        return {"ok": False, "error": warning}
    data = data or {"id": demand, "context": ctx["name"] if ctx else None, "status": "active", "repos": []}
    now = datetime.now().isoformat(timespec="seconds")
    if step and step != data.get("step"):
        data.setdefault("history", []).append({"step": step, "at": now})
        data["step"] = step
    for key, value in (("status", status), ("title", title), ("note", note), ("summary", summary.strip())):
        if value:
            data[key] = value
    for name, number in pr_map.items():
        repo = next((r for r in data.get("repos", []) if name in (
            Path(r.get("repo") or "").name.lower(), Path(r.get("path") or "").name.lower())), None)
        if repo is None:
            return {"ok": False, "error": f"--pr: the demand has no repository {name!r}"}
        repo["pr"] = number
    if task_map:
        data["tasks"] = {**data.get("tasks", {}), **task_map}
    if loop == "-":
        data.pop("loop", None)
    elif loop:
        if not DEMAND_RE.match(loop.strip().lower()):
            return {"ok": False, "error": f"invalid --loop {loop!r} (use lowercase letters, digits and -, "
                                          "e.g. bug-1234)"}
        data["loop"] = loop.strip().lower()
    for item in extra_steps or []:
        chosen = [s for s in data.get("extra_steps", []) if s != item.lstrip("-")]
        data["extra_steps"] = chosen if item.startswith("-") else [*chosen, item]
        if not data["extra_steps"]:
            data.pop("extra_steps")
    data["updated"] = now
    path = demand_path(ctx, demand)
    write_json_atomic(path, data)
    exclude_root_claude_md(path.parent)
    session_follow(ctx, demand, path.parent)
    return {"ok": True, "folder": path.parent.as_posix(), **({"warning": warning} if warning else {}), **data}


def exclude_root_claude_md(folder: Path) -> None:
    """Demand folder inside the AiDW root: a chat opened there would load the project-mode CLAUDE.md on top of the
    `aidw` skill, the same rules twice. The folder's `.claude/settings.json` (read from the session folder)
    excludes the root one; whatever is already in the file stays."""
    try:
        folder.resolve().relative_to(ROOT)
    except ValueError:
        return
    f = folder / ".claude" / "settings.json"
    try:
        data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except (OSError, json.JSONDecodeError):
        return  # a file that is not ours and that we cannot read: leave it alone
    excludes = data.setdefault("claudeMdExcludes", [])
    if ROOT_CLAUDE_MD_EXCLUDE not in excludes:
        excludes.append(ROOT_CLAUDE_MD_EXCLUDE)
        write_json_atomic(f, data)


def demand_list(cfg: dict, active_only: bool = False, stale_days: int = STALE_DAYS) -> list[dict]:
    """The context's demands, most recent first. Each one also carries `prs` (`repo=n`), `idle_days` (since the last
    `demand set`) and, when unfinished, `group` (DEMAND_GROUPS): outside steps wait on others whatever their age;
    the rest goes to `stale` once idle for more than `stale_days`."""
    ctx = load_context(cfg, Report(quiet=True))
    base = state_dir(ctx)
    outside = {*EXTERNAL_STEPS, *(s["step"] for s in context_external_steps(ctx))}
    now = datetime.now()
    out = []
    for f in sorted(base.glob("*/demand.json")) if base.is_dir() else []:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if d.get("context", ctx["name"] if ctx else None) != (ctx["name"] if ctx else None):
            continue  # another context sharing the state/ folder
        if active_only and d.get("status") in CLOSED_STATUS:
            continue
        try:
            idle = (now - datetime.fromisoformat(d["updated"])).days if d.get("updated") else None
        except (TypeError, ValueError):
            idle = None
        repos = d.get("repos", [])
        item = {"id": d.get("id", f.parent.name), "status": d.get("status"), "step": d.get("step"),
                "title": d.get("title", ""), "note": d.get("note", ""),
                "updated": d.get("updated"), "idle_days": idle,
                "folder": f.parent.as_posix(), "repos": [r.get("repo") for r in repos],
                "prs": [f"{Path(r.get('repo') or r.get('path') or '').name}={r['pr']}" for r in repos if r.get("pr")],
                "t3_link": (d.get("t3_thread") or {}).get("link") or ""}
        if d.get("status") not in CLOSED_STATUS:
            item["group"] = ("outside" if d.get("step") in outside else
                             "stale" if idle is not None and idle > stale_days else
                             "paused" if d.get("status") == "paused" else "yours")
        out.append(item)
    return sorted(out, key=lambda d: d.get("updated") or "", reverse=True)


def short(text: str, size: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= size else text[:size - 1].rstrip() + "…"


def print_demand_groups(demands: list[dict], stale_days: int) -> None:
    """`demand list --active` as text: one block per group, with the idle days, the PRs and the note."""
    for key, label in DEMAND_GROUPS:
        rows = [d for d in demands if d.get("group") == key]
        if not rows:
            continue
        print(f"{label.format(days=stale_days)} ({len(rows)})")
        for d in rows:
            idle = f"{d['idle_days']}d" if d.get("idle_days") is not None else "—"
            extra = "  ".join(x for x in ("PR " + ", ".join(d["prs"]) if d["prs"] else "",
                                          f"note: {short(d['note'], 80)}" if d.get("note") else "",
                                          f"continue in {d['t3_link']}" if d.get("t3_link") else "") if x)
            print(f"  {d['id']:<18} {d['step'] or '—':<15} {idle:>4}  {d['title']}" + (f"  [{extra}]" if extra else ""))
        print()


# ---------------------------------------------------------------------------
# Orchestrator session ↔ demand (state/sessions.json)
# ---------------------------------------------------------------------------
# The registry says the session is in orchestrator mode and which demand (context, id and folder) it drives; the
# aidw-mods read its folder without guessing the demand from the text. The `/aidw` router turns the mode on with
# `session bind --mode <mode>` once the mode is chosen (in any client); `/aidw exit` and `/aidw:done` turn it off
# (`session unbind`, and the hook where the client sends it the command).

SESSION_ENV = "CLAUDE_CODE_SESSION_ID"


def guard_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("aidw_guard", GUARD_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def session_follow(ctx: dict | None, demand: str, folder: Path) -> None:
    """`demand set` in a session already in orchestrator mode: the registry now points to this demand."""
    session = os.environ.get(SESSION_ENV)
    if not session:
        return
    try:
        guard = guard_module()
        if session not in guard.read_json(guard.SESSIONS, {}):
            return
        def change(sessions: dict) -> None:
            if session in sessions:  # left the mode between the read and the lock: do not turn it back on
                sessions[session].update(context=ctx["name"] if ctx else None, demand=demand,
                                         folder=folder.as_posix())

        guard.update_sessions(change)
    except Exception:  # the session registry never breaks demand set
        pass


def session_command(cfg: dict, args: argparse.Namespace) -> int:
    session = (args.session or os.environ.get(SESSION_ENV) or "").strip()
    if not session:
        result = {"ok": False, "error": f"no session id: pass --session or run inside Claude Code "
                                        f"({SESSION_ENV})"}
    elif args.ss_action == "unbind":
        guard_module().update_sessions(lambda s: s.pop(session, None))
        result = {"ok": True, "session": session, "bound": False}
    else:
        ctx = load_context(cfg, Report(quiet=True))
        fields: dict = {}
        if args.mode:  # the mode the session resumes with after a compaction (the `aidw` skill's modes/<mode>.md)
            mode = args.mode.strip().lower()
            if not MODE_SOURCES.get(mode):
                print(json.dumps({"ok": False, "error": f"{mode!r} is not an orchestrator mode (valid: "
                                  f"{', '.join(m for m, p in MODE_SOURCES.items() if p)})"}, ensure_ascii=False))
                return 1
            fields["mode"] = mode
        if args.request is not None:
            fields["argument"] = args.request.strip()[:200]
        if args.demand:
            demand = args.demand.strip().lower()
            path = demand_path(ctx, demand)
            if not DEMAND_RE.match(demand) or not path.exists():
                print(json.dumps({"ok": False, "error": f"demand {demand!r} has no demand.json in "
                                  f"{state_dir(ctx).as_posix()} (create it with `demand set`)"}, ensure_ascii=False))
                return 1
            fields |= {"context": ctx["name"] if ctx else None, "demand": demand, "folder": path.parent.as_posix()}

        def change(sessions: dict) -> None:
            entry = sessions.get(session) or {
                "plugin": plugin_name(ctx), "provider": "claude", "argument": "", "cwd": os.getcwd(),
                "since": datetime.now().isoformat(timespec="seconds")}
            sessions[session] = {**entry, **fields}

        entry = guard_module().update_sessions(change)[session]
        result = {"ok": True, "session": session, **entry}
        if args.demand:  # T3 Code: the demand's own thread (launched by `worktree t3-launch`) and whether this is it
            data, _, _ = load_demand(ctx, demand)
            if (data or {}).get("t3_thread"):
                result["t3_thread"] = data["t3_thread"]
            if detect_host(cfg)[0] == "t3-code":
                result["in_workspace"] = t3_here(demand, data)
                result["t3_migrate"] = not result["in_workspace"] and any(
                    e["demand"] == demand and e.get("status") == "active" and e.get("layout") != "t3"
                    and not e.get("pr") and Path(e["path"]).is_dir() for e in load_registry()["worktrees"])
    if args.json or not result["ok"]:
        print(json.dumps(result, ensure_ascii=False))
    elif args.ss_action == "unbind":
        print(f"session {session[:8]}: out of orchestrator mode")
    else:
        print(f"session {session[:8]}: orchestrator mode" + (f", demand {result['demand']} ({result['context']})"
                                                             if result.get("demand") else ", no demand yet"))
        link = (result.get("t3_thread") or {}).get("link")
        if link and not result.get("in_workspace"):
            print(f"continue in {link} (the demand's T3 thread)")
        elif result.get("in_workspace"):
            print("T3 Code: this thread is the demand's workspace; continue here")
        if result.get("t3_migrate"):
            print(f"T3 Code: the demand has AiDW worktrees outside T3; ask the user now, before anything else "
                  f"(even if this step changes no code), whether to run `worktree t3-migrate --demand "
                  f"{result['demand']}` (backup, then a T3 thread on the same branch)")
    return 0 if result["ok"] else 1


def demand_command(cfg: dict, args: argparse.Namespace) -> int:
    if args.dm_action == "set":
        result = demand_set(cfg, args.id, args.step or "", args.status or "", args.title or "", args.note or "",
                            args.summary or "", args.pr, args.task, args.loop, args.extra_step)
        if not args.json:  # one line: the whole demand.json (with history) would only weigh on the chat
            if result["ok"]:
                print(f"{result['id']}: {result.get('step') or '—'} ({result.get('status') or '—'})"
                      + (f" — warning: {result['warning']}" if result.get("warning") else ""))
            else:
                print(f"error: {result['error']}")
            return 0 if result["ok"] else 1
    elif args.dm_action == "show":
        ctx = load_context(cfg, Report(quiet=True))
        data, warning, _ = load_demand(ctx, args.id)
        result = {"ok": True, "folder": demand_path(ctx, args.id).parent.as_posix(), **data} if data else \
            {"ok": False, "error": warning or f"demand {args.id!r} has no demand.json in {state_dir(ctx).as_posix()}"}
    else:
        result = {"ok": True, "demands": demand_list(cfg, args.active, args.stale_days)}
    if args.json or args.dm_action != "list":
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif not result["demands"]:
        print("No" + (" active" if args.active else "") + " demands.")
    elif args.active:
        print_demand_groups(result["demands"], args.stale_days)
    else:
        for d in result["demands"]:
            print(f"  {d['id']:<18} {d['status'] or '—':<7} {d['step'] or '—':<15} {d['updated'] or '':<20} {d['title']}")
    return 0 if result["ok"] else 1


# ---------------------------------------------------------------------------
# Global install in Codex (aidw.py install --provider codex)
# ---------------------------------------------------------------------------

CODEX_NO_IMPLICIT = "policy:\n  allow_implicit_invocation: false\n"  # agents/openai.yaml: only when invoked


def codex_skill_copy(text: str, name: str) -> str:
    """SKILL.md for Codex: name `aidw-<name>`, the AiDW notice and {{root}} resolved. `disable-model-invocation`
    becomes agents/openai.yaml; `user-invocable` is dropped (Codex does not hide skills from the user: every
    `$aidw-*` shows up)."""
    text = re.sub(r"(?m)^disable-model-invocation:.*\n", "", guard_skill(text), count=1)  # in Codex: agents/openai.yaml
    text = re.sub(r"(?m)^user-invocable:.*\n", "", text, count=1)
    return re.sub(r"(?m)^name:\s*.*$", f"name: {CODEX_NS}{name}", text, count=1)


def is_aidw_hook_group(g: dict) -> bool:
    return any(GUARD_SCRIPT.name in str(h.get("command", "")) for h in g.get("hooks", []))


def remove_codex_hooks(data: dict) -> dict:
    """Removes from hooks.json the groups that old AiDW installs added (the user's own stay; `migrate`)."""
    hooks = data.setdefault("hooks", {})
    for event in list(hooks):
        hooks[event] = [g for g in hooks[event] if not is_aidw_hook_group(g)]
        if not hooks[event]:
            hooks.pop(event)
    if not hooks:
        data.pop("hooks")
    return data


def codex_multi_agent_enabled() -> bool:
    """`[features] multi_agent_v2 = true` in ~/.codex/config.toml: without it, the orchestrator does not call
    `spawn_agent`."""
    try:
        return load_toml(CODEX_HOME / "config.toml").get("features", {}).get("multi_agent_v2") is True
    except (OSError, tomllib.TOMLDecodeError):
        return False


CODEX_MULTI_AGENT_HINT = ("the AiDW orchestrator in Codex uses `spawn_agent`: turn on `multi_agent_v2` in your "
                          "~/.codex/config.toml (`[features]` → `multi_agent_v2 = true`) or open it with "
                          "`python aidw.py open --provider codex`, which already passes `--enable multi_agent_v2`")


def build_codex_install(cfg: dict, catalog: dict, rep: Report) -> dict | None:
    """{file: bytes} of the AiDW agents and skills, with `aidw-*` names: the Codex install is only that
    (no rules, hooks or profile; see docs/claude-and-codex.md)."""
    ccfg = json.loads(json.dumps(cfg))
    ccfg["provider"]["name"], ccfg["delegation"]["mode"] = "codex", "native"
    ref_dir = CODEX_SKILLS_HOME / "aidw" / "reference"
    sub = Report(quiet=True)  # warnings about another provider's models are expected here (the Codex tier applies)
    b = build(ccfg, catalog, sub, ns=CODEX_NS, ref_dir=ref_dir)
    for e in sub.errors:
        rep.error(e)
    if b is None:
        return None
    resolved, ctx = b["resolved"], b["ctx"]
    files: dict[Path, bytes] = {}
    for role, g in b["agents"].items():
        a = resolved[role]
        meta = {**g["meta"], "description": f"{PLUGIN_GUARD} {g['meta']['description']}"}
        files[CODEX_AGENTS_HOME / f"{CODEX_NS}{a['name']}.toml"] = render_codex_role(
            a, meta, g["prompt"], a["name"], a["model"], a["effort"], ns=CODEX_NS).encode("utf-8")
    for name, src in shipped_skills(b).items():
        for f in sorted(src.rglob("*")):
            if f.is_file():
                data = f.read_bytes()
                if f.name == "SKILL.md":
                    data = codex_skill_copy(data.decode("utf-8"), name).encode("utf-8")
                elif f.suffix == ".md":
                    data = data.replace(b"{{root}}", ROOT.as_posix().encode("utf-8"))
                files[CODEX_SKILLS_HOME / f"{CODEX_NS}{name}" / f.relative_to(src)] = data
        if read_frontmatter(src / "SKILL.md")[0].get("disable-model-invocation") == "true":  # only when invoked
            files[CODEX_SKILLS_HOME / f"{CODEX_NS}{name}" / "agents" / "openai.yaml"] = CODEX_NO_IMPLICIT.encode("utf-8")
    entry = CODEX_SKILLS_HOME / "aidw"
    files[entry / "SKILL.md"] = aidw_skill(plugin_name(), b, entry, provider="codex").encode("utf-8")
    files[entry / "agents" / "openai.yaml"] = CODEX_NO_IMPLICIT.encode("utf-8")
    for mode in MODE_SOURCES:
        if mode not in ("pr-review", "diff"):  # diff: Claude only
            files[entry / "modes" / f"{mode}.md"] = mode_file(mode, plugin_name(), b, entry, provider="codex",
                                                              language=ui_language(cfg)).encode("utf-8")
    for name, r in b["orchestrator_refs"].items():
        files[ref_dir / f"{name}.md"] = r["content"].encode("utf-8")
    listing = CODEX_SKILLS_HOME / f"{CODEX_NS}list"
    files[listing / "SKILL.md"] = list_skill(plugin_name(), provider="codex", language=ui_language(cfg)).encode("utf-8")
    files[listing / "agents" / "openai.yaml"] = CODEX_NO_IMPLICIT.encode("utf-8")
    return {"files": files, "ctx": ctx, "resolved": resolved, "servers": b["servers"]}


def remove_empty_codex_dirs(paths) -> None:
    """Deletes the empty folders the AiDW files left in Codex (walks up to the root folders, which stay)."""
    for d in sorted({Path(k).parent for k in paths}, key=lambda x: -len(x.parts)):
        while d not in (CODEX_SKILLS_HOME, CODEX_AGENTS_HOME, CODEX_HOME, CODEX_GLOBAL_RULES.parent) and d.is_dir() \
                and not any(d.iterdir()):
            d.rmdir()
            d = d.parent


def install_codex(cfg: dict, catalog: dict, dry: bool, force: bool) -> bool:
    """Global install in Codex: only the agents (`~/.codex/agents/aidw-*.toml`) and the skills
    (`~/.agents/skills/aidw-*`). Rules, hooks, profile and MCPs stay with the user's Codex; the rest of AiDW belongs
    to Claude Code."""
    heading("Global install in Codex — agents and skills" + (" (dry-run)" if dry else ""))
    rep = Report()
    built = build_codex_install(cfg, catalog, rep)
    if built is None:
        print("\nFix the errors above and run again.")
        return False
    manifest = load_manifest()
    old = manifest.get("codex", {})
    files = built["files"]
    conflicts = [k for k, h in old.get("files", {}).items() if Path(k).is_file() and sha(Path(k).read_bytes()) != h]
    if conflicts and not force:
        for k in conflicts:
            rep.error(f"{k} was changed outside AiDW; change the sources (the file is generated) or run with --force")
        return False
    changed = 0
    for path, content in files.items():
        if path.is_file() and path.read_bytes() == content:
            continue
        changed += 1
        if not dry:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
    for k in old.get("files", {}):
        if Path(k) not in files and Path(k).is_file():
            changed += 1
            if not dry:
                Path(k).unlink()
    if not dry:  # folders of skills no longer generated (e.g. aidw-lev → aidw-survey) are not left empty
        remove_empty_codex_dirs(old.get("files", {}))
    agents = sum(1 for k in files if k.parent == CODEX_AGENTS_HOME)
    skills = len({k.relative_to(CODEX_SKILLS_HOME).parts[0] for k in files if CODEX_SKILLS_HOME in k.parents})
    rep.ok(f"{agents} agents in {CODEX_AGENTS_HOME}, {skills} skills in {CODEX_SKILLS_HOME} "
           f"({changed} file(s) {'to change' if dry else 'changed'})")
    if not dry:
        manifest["codex"] = {"files": {str(k): sha(v) for k, v in files.items()}}
        write_if_changed(INSTALL_MANIFEST, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", dry, Report(quiet=True))
    if not codex_multi_agent_enabled():
        rep.warn(CODEX_MULTI_AGENT_HINT)
    rep.info("in Codex, AiDW is only agents and skills: no rules, hooks, guard, profile or per-agent MCP "
             "(docs/claude-and-codex.md)")
    print(f"\nDone{' (nothing was changed: dry-run)' if dry else ''}. In Codex: `python aidw.py open --provider codex` "
          "and call $aidw <demand or text>.")
    return not rep.errors


def uninstall_codex(dry: bool) -> bool:
    heading("Global uninstall from Codex" + (" (dry-run)" if dry else ""))
    rep = Report()
    manifest = load_manifest()
    old = manifest.get("codex")
    if not old:
        rep.info("nothing installed by AiDW in Codex")
        return True
    for k, h in old.get("files", {}).items():
        path = Path(k)
        if not path.is_file():
            continue
        if sha(path.read_bytes()) != h:
            rep.warn(f"{k} was changed outside AiDW; kept")
        elif not dry:
            path.unlink()
    if not dry:
        remove_empty_codex_dirs(old.get("files", {}))
        manifest.pop("codex")
        if manifest.get("plugins") or manifest.get("files") or manifest.get("gemini"):
            write_if_changed(INSTALL_MANIFEST, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", dry, rep)
        elif INSTALL_MANIFEST.exists():
            INSTALL_MANIFEST.unlink()
    print(f"\nDone{' (nothing was changed: dry-run)' if dry else ''}.")
    return not rep.errors


def check_codex_install(rep: Report, cfg: dict, catalog: dict) -> None:
    heading("Global install (Codex — agents and skills)")
    old = load_manifest().get("codex")
    if not old:
        rep.info("not installed (optional): `python aidw.py install --provider codex`")
        return
    missing = [k for k in old.get("files", {}) if not Path(k).is_file()]
    built = build_codex_install(cfg, catalog, Report(quiet=True))
    stale = [] if built is None else [p for p, c in built["files"].items() if not p.is_file() or p.read_bytes() != c]
    if missing:
        rep.warn(f"{len(missing)} AiDW file(s) disappeared from Codex (e.g. {missing[0]}) — run install")
    elif stale:
        rep.warn(f"Codex is out of date ({len(stale)} file(s), e.g. {stale[0].name}): run "
                 "`python aidw.py install` (updates Claude and Codex)")
    else:
        rep.ok(f"{len(old.get('files', {}))} AiDW files in Codex (agents and skills), up to date")
    if CODEX_PROFILE.is_file() or CODEX_GLOBAL_RULES.is_file():
        rep.warn("leftovers of an old install in Codex (AiDW profile or rules): run `python aidw.py migrate "
                 "--apply` and install to remove them")
    if codex_multi_agent_enabled():
        rep.ok("multi_agent_v2 on in ~/.codex/config.toml")
    else:
        rep.info(CODEX_MULTI_AGENT_HINT)


# ---------------------------------------------------------------------------
# Global install in Gemini CLI (aidw.py install --provider gemini)
# ---------------------------------------------------------------------------

def render_gemini_subagent(role: str, a: dict, meta: dict, prompt: str, model_id: str,
                           ctx: dict | None, servers: dict) -> str:
    """Gemini CLI subagent definition (.md with frontmatter: name, description, model, tools, mcpServers)."""
    entry = claude_agent_entry(role, meta, prompt, ctx, servers)
    tools = [t for t in entry.get("tools", []) if not t.startswith("mcp__")]
    if role in READ_ONLY_ROLES:
        tools = [t for t in tools if t not in ("Edit", "Write", "MultiEdit", "NotebookEdit")]
    mcps = sorted(mcp_for_role(servers, role))
    desc = f"{PLUGIN_GUARD} {meta['description']}"
    front = [
        "---",
        f"name: {a['name']}",
        f"description: {json.dumps(desc, ensure_ascii=False)}",
    ]
    if model_id:
        front.append(f"model: {model_id}")
    if tools:
        front.append("tools: " + ", ".join(tools))
    if mcps:
        front.append("mcpServers: " + ", ".join(mcps))
    front.append("---")
    return "\n".join(front) + "\n\n" + prompt


def gemini_mcp_servers(servers: dict) -> dict:
    """Renders enabled MCP servers for gemini-extension.json (`mcpServers`)."""
    out: dict[str, dict] = {}
    for key, s in servers.items():
        if s.get("type") == "stdio":
            entry = {"command": s["command"], "args": list(s.get("args") or [])}
            if s.get("env"):
                entry["env"] = dict(s["env"])
            out[key] = entry
        elif s.get("type") == "http":
            out[key] = {"httpUrl": s["url"]}
    return out


def build_gemini_install(cfg: dict, catalog: dict, rep: Report, capabilities: dict | None = None) -> dict | None:
    """Renders the Gemini CLI extension (`~/.gemini/extensions/aidw/`): gemini-extension.json (with contextFileName
    and mcpServers), GEMINI.md, 6 subagents, modes, references and skills."""
    b = build(cfg, catalog, rep, ns="", ref_dir=GEMINI_EXT_DIR / "reference")
    if b is None:
        return None
    resolved, ctx, servers = b["resolved"], b["ctx"], b["servers"]
    gem_models = resolve_provider_models("gemini", cfg, catalog, capabilities, chat_provider="gemini")
    files: dict[Path, bytes] = {}
    for role, g in b["agents"].items():
        a = resolved[role]
        tier = DEFAULT_AGENTS.get(role, {}).get("tier", "mid")
        tm = gem_models["tiers"].get(tier)
        model_id = tm["model_id"] if tm else ""
        files[GEMINI_EXT_DIR / "agents" / f"{a['name']}.md"] = render_gemini_subagent(
            role, a, g["meta"], g["prompt"], model_id, ctx, servers).encode("utf-8")
    for name, src in shipped_skills(b).items():
        for f in sorted(src.rglob("*")):
            if f.is_file():
                data = f.read_bytes()
                if f.suffix == ".md":
                    data = data.replace(b"{{root}}", ROOT.as_posix().encode("utf-8"))
                files[GEMINI_EXT_DIR / "skills" / name / f.relative_to(src)] = data
    for mode in MODE_SOURCES:
        if mode not in ("pr-review", "diff"):
            files[GEMINI_EXT_DIR / "modes" / f"{mode}.md"] = mode_file(
                mode, plugin_name(), b, GEMINI_EXT_DIR, provider="claude",
                language=ui_language(cfg)).encode("utf-8")
    for name, r in b["orchestrator_refs"].items():
        files[GEMINI_EXT_DIR / "reference" / f"{name}.md"] = r["content"].encode("utf-8")
    files[GEMINI_EXT_DIR / "GEMINI.md"] = (
        f"<!-- {GENERATED_MARK} install --provider gemini; do not edit. -->\n\n"
        + aidw_skill(plugin_name(), b, GEMINI_EXT_DIR, provider="claude")
    ).encode("utf-8")
    version = f"{PLUGIN_VERSION_BASE}-{sha(b''.join(str(k).encode() + v for k, v in sorted(files.items())))[:10]}"
    ext_manifest = {
        "name": "aidw",
        "version": version,
        "description": "AiDW — orchestrator and specialized agents",
        "contextFileName": "GEMINI.md",
        "mcpServers": gemini_mcp_servers(servers),
    }
    files[GEMINI_EXT_DIR / "gemini-extension.json"] = (json.dumps(ext_manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    return {"files": files, "version": version, "ctx": ctx, "resolved": resolved, "servers": servers}


def remove_empty_gemini_dirs(paths) -> None:
    for d in sorted({Path(k).parent for k in paths}, key=lambda x: -len(x.parts)):
        while d not in (GEMINI_EXT_DIR.parent, GEMINI_HOME) and d.is_dir() and not any(d.iterdir()):
            d.rmdir()
            d = d.parent


def install_gemini(cfg: dict, catalog: dict, dry: bool, force: bool) -> bool:
    """Global install in Gemini CLI: generates the `aidw` extension under ~/.gemini/extensions/aidw/."""
    heading("Global install in Gemini CLI — extension" + (" (dry-run)" if dry else ""))
    rep = Report()
    built = build_gemini_install(cfg, catalog, rep)
    if built is None:
        print("\nFix the errors above and run again.")
        return False
    manifest = load_manifest()
    old = manifest.get("gemini", {})
    files = built["files"]
    conflicts = [k for k, h in old.get("files", {}).items() if Path(k).is_file() and sha(Path(k).read_bytes()) != h]
    if conflicts and not force:
        for k in conflicts:
            rep.error(f"{k} was changed outside AiDW; change the sources (the file is generated) or run with --force")
        return False
    changed = 0
    for path, content in files.items():
        if path.is_file() and path.read_bytes() == content:
            continue
        changed += 1
        if not dry:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
    for k in old.get("files", {}):
        if Path(k) not in files and Path(k).is_file():
            changed += 1
            if not dry:
                Path(k).unlink()
    if not dry:
        remove_empty_gemini_dirs(old.get("files", {}))
    agents = sum(1 for k in files if k.parent == GEMINI_EXT_DIR / "agents")
    rep.ok(f"extension aidw {built['version']} in {GEMINI_EXT_DIR}: {agents} agents "
           f"({changed} file(s) {'to change' if dry else 'changed'})")
    if not dry:
        manifest["gemini"] = {"version": built["version"], "files": {str(k): sha(v) for k, v in files.items()}}
        write_if_changed(INSTALL_MANIFEST, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", dry, Report(quiet=True))
    print(f"\nDone{' (nothing was changed: dry-run)' if dry else ''}. In Gemini CLI, open a new session with the aidw extension.")
    return not rep.errors


def uninstall_gemini(dry: bool) -> bool:
    heading("Global uninstall from Gemini CLI" + (" (dry-run)" if dry else ""))
    rep = Report()
    manifest = load_manifest()
    old = manifest.get("gemini")
    if not old:
        rep.info("nothing installed by AiDW in Gemini CLI")
        return True
    for k, h in old.get("files", {}).items():
        path = Path(k)
        if not path.is_file():
            continue
        if sha(path.read_bytes()) != h:
            rep.warn(f"{k} was changed outside AiDW; kept")
        elif not dry:
            path.unlink()
    if not dry:
        remove_empty_gemini_dirs(old.get("files", {}))
        manifest.pop("gemini")
        if manifest.get("plugins") or manifest.get("files") or manifest.get("codex"):
            write_if_changed(INSTALL_MANIFEST, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", dry, rep)
        elif INSTALL_MANIFEST.exists():
            INSTALL_MANIFEST.unlink()
    print(f"\nDone{' (nothing was changed: dry-run)' if dry else ''}.")
    return not rep.errors


def check_gemini_install(rep: Report, cfg: dict, catalog: dict) -> None:
    heading("Global install (Gemini CLI — extension)")
    old = load_manifest().get("gemini")
    if not old:
        rep.info("not installed (optional): `python aidw.py install --provider gemini`")
        return
    missing = [k for k in old.get("files", {}) if not Path(k).is_file()]
    built = build_gemini_install(cfg, catalog, Report(quiet=True))
    stale = [] if built is None else [p for p, c in built["files"].items() if not p.is_file() or p.read_bytes() != c]
    if missing:
        rep.warn(f"{len(missing)} AiDW file(s) disappeared from Gemini extension (e.g. {missing[0]}) — run install")
    elif stale:
        rep.warn(f"Gemini extension is out of date ({len(stale)} file(s), e.g. {stale[0].name}): run "
                 "`python aidw.py install --provider gemini`")
    else:
        rep.ok(f"Gemini extension aidw {old.get('version', '?')} ({len(old.get('files', {}))} files), up to date")


def demand_worktrees(demand: str) -> list[dict]:
    """Active worktrees of the demand; `1234` also finds `us-1234`/`bug-1234`."""
    demand = demand.strip().lower()
    return [e for e in load_registry()["worktrees"] if e["status"] == "active" and
            (e["demand"] == demand or (demand.isdigit() and e["demand"].endswith("-" + demand)))]


def open_command(cfg: dict, provider: str, demand: str, path: str, print_only: bool, orchestrate: bool = True,
                 repo: str = "", app: bool = False) -> int:
    """Opens Claude or Codex right in the demand folder (its worktree) — Codex with `multi_agent_v2` — and, with
    `--demand`, calls the orchestrator to resume the demand (the session's first message). A demand with more than
    one repository: the session opens in the demand folder, which holds the worktrees (`/aidw diff` switches the
    diff panel between them); with `--repo`, or with old-format worktrees, in that worktree (default: the first one
    created), and the others come in through `--add-dir`."""
    target = Path(path).resolve() if path else Path.cwd()
    folder = prompt = None
    extra: list[Path] = []
    shared: list[Path] = []
    if demand:
        hits = demand_worktrees(demand)
        ids = sorted({e["demand"] for e in hits})
        if not hits or len(ids) > 1:
            print(f"[error] {'no active worktree' if not hits else 'more than one demand (' + ', '.join(ids) + ')'} "
                  f"for {demand!r} (`aidw.py worktree list`)")
            return 1
        main = hits[0]
        if repo:
            chosen = [e for e in hits if norm_path(e["repo"]) == norm_path(repo) or Path(e["repo"]).name.lower() ==
                      Path(repo).name.lower()]
            if len(chosen) != 1:
                print(f"[error] demand {ids[0]} does not have exactly one worktree in {repo!r}; its repositories: "
                      + ", ".join(e["repo"] for e in hits))
                return 1
            main = chosen[0]
        extra = [Path(e["path"]) for e in hits if e is not main]
        demand, target = main["demand"], Path(main["path"])
        parents = {norm_path(Path(e["path"]).parent) for e in hits}
        if (provider == "claude" or app) and not repo and len(hits) > 1 and len(parents) == 1 and \
                all(in_demand_folder(e) for e in hits):
            target, extra = Path(main["path"]).parent, []  # the demand folder: the worktrees are inside it
        ctx = load_context(cfg, Report(quiet=True))
        folder = state_dir(ctx) / demand
        if provider == "claude":  # the whole context (plans, reports, references) opens in the app; covers the folder
            shared = [d for d in session_dirs(ctx) if d.is_dir()]
            folder = None if any(d == folder or d in folder.parents for d in shared) else folder
        manifest = load_manifest()
        installed = bool(manifest.get("codex")) if provider == "codex" else bool(manifest.get("plugins"))
        if orchestrate and installed:
            prompt = f"$aidw go {demand}" if provider == "codex" else f"/{plugin_name()}:aidw go {demand}"
        elif orchestrate:
            print(f"[warn]  AiDW is not installed in {provider} (`aidw.py install --provider {provider}`): "
                  "opening without calling the orchestrator")
    exe = shutil.which(provider) or (provider if print_only else None)
    if not exe:
        print(f"[error] CLI `{provider}` not found")
        return 1
    if app:  # Codex desktop app: opens the folder as a workspace; the conversation starts empty
        cmd = [exe, "app", str(target)]
        print(f"[ok]    in the app, start the conversation with `{prompt or '$aidw go <demand>'}`")
        print(f"Opening the Codex app in {target}: {subprocess.list2cmdline([Path(exe).stem, *cmd[1:]])}")
        return 0 if print_only else subprocess.run(cmd, cwd=target).returncode
    if provider == "codex":  # no AiDW profile: only the subagent and the AiDW folder (demand artifacts) allowed
        cmd = [exe, "-C", str(target), "--enable", "multi_agent_v2", "--add-dir", str(ROOT)]
    else:
        cmd = [exe]
    for d in [*extra, *shared, *([folder] if folder else [])]:
        cmd += ["--add-dir", str(d)]
    if extra:
        print(f"[ok]    the demand has {len(extra) + 1} worktrees: the session opens in {target} and the others come "
              "in through --add-dir (switch with --repo)")
    elif demand and not (target / ".git").exists():
        print(f"[ok]    demand folder {target}: the worktrees are inside; /aidw diff switches the diff panel "
              "between them")
    if prompt:
        cmd.append(prompt)
    print(f"Opening {provider} in {target}: {subprocess.list2cmdline([Path(exe).stem, *cmd[1:]])}")
    if print_only:
        return 0
    return subprocess.run(cmd, cwd=target).returncode


# ---------------------------------------------------------------------------
# Overview: aidw.py status
# ---------------------------------------------------------------------------

def status_data(cfg: dict, catalog: dict) -> dict:
    """Quick snapshot (without calling the CLIs): context, install, active demands with each one's worktree and
    what needs attention. The full diagnosis is `doctor`."""
    ctx = load_context(cfg, Report(quiet=True))
    manifest = load_manifest()
    claude = {"installed": bool(manifest.get("plugins"))}
    if claude["installed"]:
        plug = build_plugin(cfg, catalog, Report(quiet=True)) if cfg["provider"]["name"] == "claude" else None
        claude.update(version=manifest.get("version"), sources=plug["version"] if plug else None,
                      cli=installed_plugins().get(manifest["plugins"][-1], "") if manifest.get("cli", True) else None,
                      cli_done=manifest.get("cli_done", True), context=manifest.get("context"))
    codex = {"installed": bool(manifest.get("codex"))}
    if codex["installed"]:
        files = manifest["codex"].get("files", {})
        codex.update(files=len(files), missing=sum(not Path(k).is_file() for k in files))
    reg = load_registry()["worktrees"]
    demands = demand_list(cfg, active_only=True)
    known = {d["id"] for d in demand_list(cfg)}
    for d in demands:
        d["worktrees"] = [{**e, **worktree_state(e)} for e in reg if e["status"] == "active" and e["demand"] == d["id"]]
    attention = []
    active_ids = {d["id"] for d in demands}
    for e in reg:
        if e["status"] != "active" or e["demand"] in active_ids:
            continue
        state = worktree_state(e)
        if not state["exists"]:
            attention.append(f"orphan worktree of {e['demand']} (the folder is gone): `aidw.py worktree cleanup`")
        elif e["demand"] in known:
            pending = state.get("error") or ("has uncommitted changes" if state["dirty"] else
                                             "has unpublished commits" if state["ahead"] and not state["published"]
                                             else "")
            attention.append(f"worktree of finished demand {e['demand']} ({e['path']}) " +
                             (f"{pending}: check before removing" if pending else
                              f"can go: `aidw.py worktree remove {e['demand']}`"))
        elif e.get("context") == (ctx["name"] if ctx else None):
            attention.append(f"worktree of {e['demand']} ({e['path']}) without demand.json: "
                             f"`aidw.py demand set {e['demand']} --status active` or `worktree remove`")
    notes_dir = kb_dir(ctx) / KB_TYPES["demanda"] if kb_dir(ctx) else None
    for d in demand_list(cfg) if notes_dir else []:
        if (d["status"] == "done" and any(Path(d["folder"]).glob("learnings-*.md"))
                and not (notes_dir / f"{d['id']}.md").is_file()):
            attention.append(f"finished demand {d['id']} has learnings that did not go to the knowledge "
                             "base: run `/aidw:done` in one of its sessions")
    if claude["installed"] and ctx and claude.get("context") != ctx["name"]:
        attention.append(f"the plugin was installed with context {claude.get('context')!r} and the active one is "
                         f"{ctx['name']!r}: `aidw.py install`")
    return {"context": {"name": ctx["name"], "description": ctx["description"]} if ctx else None,
            "execution": {"profile": cfg["execution"]["profile"], "providers": execution_providers(cfg)},
            "state_dir": state_dir(ctx).as_posix(), "claude": claude, "codex": codex, "demands": demands,
            "attention": attention}


def status_command(cfg: dict, catalog: dict, as_json: bool) -> int:
    data = status_data(cfg, catalog)
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    ctx = data["context"]
    print(f"AiDW — context {ctx['name']}: {ctx['description']}" if ctx else "AiDW — no active context")
    ex = data["execution"]
    print(f"Execution profile: {ex['profile']} · providers: {', '.join(ex['providers'])}")
    rep = Report()
    heading("Install")
    c = data["claude"]
    if not c["installed"]:
        rep.info("Claude: not installed for every folder (`aidw.py install`)")
    elif c.get("cli") is not None and not c["cli_done"]:
        rep.warn("Claude: the last install stopped at Claude Code (plugin or MCP): `aidw.py install`")
    elif c.get("sources") and c["sources"] != c["version"]:
        rep.warn(f"Claude: the sources changed since the install ({c['version']} → {c['sources']}): "
                 "`aidw.py install`")
    elif c.get("cli") is not None and c["cli"] != c["version"]:
        rep.warn(f"Claude: Claude has plugin {c['cli'] or '(missing)'} and the generated one is {c['version']}: "
                 "`aidw.py install`")
    else:
        rep.ok(f"Claude: plugin {plugin_name()} {c['version']}, up to date")
    x = data["codex"]
    if not x["installed"]:
        rep.info("Codex: not installed (`aidw.py install --provider codex`)")
    elif x["missing"]:
        rep.warn(f"Codex: {x['missing']} of {x['files']} AiDW files disappeared: `aidw.py install --provider codex`")
    else:
        rep.ok(f"Codex: {x['files']} files (agents and skills)")
    heading(f"Active demands ({len(data['demands'])})")
    if not data["demands"]:
        print(f"  none in {data['state_dir']}")
    for d in data["demands"]:
        print(f"  {d['id']:<16} {d['status'] or '—':<7} {d['step'] or '—':<15} {(d['updated'] or '')[:16]:<17} {d['title']}")
        if d.get("note"):
            print(f"  {'':<16} note: {d['note']}")
        for w in d["worktrees"]:
            if not w["exists"]:
                state = "the folder is gone"
            elif w.get("error"):
                state = w["error"]
            else:
                state = ("with changes" if w["dirty"] else "clean") + f", {w['ahead']} commit(s) ahead of the base" + \
                        (" (published)" if w["ahead"] and w["published"] else "")
            print(f"  {'':<16} {w['path']} ({w['branch']}): {state}")
        if not d["worktrees"]:
            print(f"  {'':<16} no worktree (read-only or not created yet)")
    if data["attention"]:
        heading("Attention")
        for a in data["attention"]:
            rep.warn(a)
    if data["demands"]:
        print("\nResume: `aidw.py open --demand <id>` (Claude) or `--provider codex`.")
    return 0


# ---------------------------------------------------------------------------
# Contexts: aidw.py context list / check / use / create (context-* skills)
# ---------------------------------------------------------------------------

def remote_host(url: str | None) -> str | None:
    """Only the remote's host: the URL may have an embedded user/token and is never shown."""
    if not url:
        return None
    if "://" not in url and "@" not in url and re.match(r"^([A-Za-z]:[\/]|/|\.)", url.strip()):
        return "local"
    m = re.match(r"^(?:[a-z+]+://)?(?:[^@/]+@)?([^/:]+)", url.strip())
    return m.group(1) if m else "?"


def context_status(cfg: dict, name: str) -> dict:
    d = CONTEXTS_DIR / name
    info = {"name": name, "active": cfg["context"]["active"] == name, "path": d.as_posix()}
    try:
        raw = load_toml(d / "context.toml")
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return {**info, "ok": False, "error": f"invalid context.toml: {exc}"}
    info.update(description=raw.get("description", name), systems=sorted(raw.get("systems", {})),
                state_dir=expand_vars(raw.get("state_dir", "state"), path_vars(d)))
    info["git"] = (d / ".git").exists()
    info["remote"] = remote_host(git_out(d, "remote", "get-url", "origin")) if info["git"] else None
    ignored = run(["git", "check-ignore", "-q", rel(d)]) is not None
    info["ignored_by_aidw"] = ignored or run(["git", "rev-parse", "--is-inside-work-tree"]) is None
    manifest = load_manifest()
    info["plugin_installed"] = bool(manifest) and manifest.get("context") == name
    info["ok"] = True
    return info


def context_list(cfg: dict) -> list[dict]:
    return [context_status(cfg, n) for n in list_contexts()]


def context_check(cfg: dict, catalog: dict, name: str, fetch: bool = False) -> dict:
    """Validates a context as if it were active: full build, its own repository, an exclusive state folder and its
    upstreams (`fetch` refreshes their remote refs first: `context check`; `context use` does not fetch)."""
    if name not in list_contexts():
        return {"ok": False, "errors": [f"context {name!r} does not exist in {rel(CONTEXTS_DIR)}/"], "warnings": []}
    test_cfg = json.loads(json.dumps(cfg))
    test_cfg["context"]["active"] = name
    rep = Report(quiet=True)
    build(test_cfg, catalog, rep)
    errors, warnings = list(rep.errors), list(rep.warnings)
    ctx = load_context(test_cfg, Report(quiet=True))
    kb = kb_check(ctx)
    errors += [f"knowledge base: {e}" for e in kb["errors"]]
    warnings += [f"knowledge base: {w}" for w in kb["warnings"]]
    priv = privacy_check(ctx)
    errors += priv["errors"]
    errors += context_code_check(ctx)
    warnings += upstream_check(ctx, fetch=fetch)
    st = context_status(cfg, name)
    if not st.get("git"):
        warnings.append(f"{rel(CONTEXTS_DIR / name)} is not its own Git repository (run `git init` in it)")
    if not st.get("ignored_by_aidw"):
        errors.append(f"{rel(CONTEXTS_DIR / name)} is NOT in the AiDW .gitignore (the private content would leak)")
    mine = st.get("state_dir")
    for other in list_contexts():
        if other != name and context_status(cfg, other).get("state_dir") == mine:
            errors.append(f"state_dir {mine!r} is the same as context {other!r}'s: each context needs its own folder")
    return {"ok": not errors, "errors": errors, "warnings": warnings, **{k: st.get(k) for k in ("description", "systems")}}


def context_code_check(ctx: dict | None) -> list[str]:
    """The context repository never receives code: under its demand folder (`state_dir`, when inside the context)
    there is no `.git` (file or folder), no nested repository or gitlink (mode 160000) and no junction/symlink."""
    if not ctx:
        return []
    demands, cdir = state_dir(ctx), ctx["dir"]
    if not path_inside(demands, cdir) or not demands.is_dir():
        return []
    errors: list[str] = []

    def walk(d: Path) -> None:
        try:
            children = sorted(d.iterdir())
        except OSError:
            return
        for c in children:
            if is_link(c):
                errors.append(f"{c.as_posix()} is a junction/symlink inside the context's demand folder: remove only "
                              "the link (rmdir on Windows, rm on the link elsewhere; never delete recursively through "
                              "it) — code lives in the worktrees, never in the context")
            elif c.name == ".git":
                errors.append(f"{c.as_posix()} is a Git repository inside the context's demand folder: move that code "
                              "out (to a worktree) and remove the nested .git — the context never receives code")
            elif c.is_dir():
                walk(c)

    walk(demands)
    if (cdir / ".git").exists():
        rel_demands = Path(os.path.relpath(demands, cdir)).as_posix()
        for line in (git_out(cdir, "ls-files", "-s", "--", rel_demands) or "").splitlines():
            if line.startswith("160000"):
                errors.append(f"{line.split(chr(9), 1)[-1]} is a gitlink (nested repository) in the context's index: "
                              f"run `git -C \"{cdir.as_posix()}\" rm --cached <path>` and move the code out")
    return errors


def privacy_check(ctx: dict | None, root: Path | None = None) -> dict:
    """Scans git-tracked AiDW files outside contexts/ for sensitive context terms declared in [privacy] terms."""
    base = root or ROOT
    priv = (ctx or {}).get("privacy") if isinstance((ctx or {}).get("privacy"), dict) else {}
    terms = [str(t).strip() for t in (priv.get("terms") or []) if isinstance(t, str) and str(t).strip()]
    ignore = {
        str(p).replace("\\", "/").lstrip("./")
        for p in (priv.get("ignore") or [])
        if isinstance(p, str) and str(p).strip()
    }
    if not terms:
        return {"ok": True, "terms": [], "scanned": 0, "hits": [], "errors": []}
    ls = subprocess.run(["git", "-C", str(base), "ls-files", "-z"], capture_output=True)
    if ls.returncode != 0:
        return {"ok": True, "terms": terms, "scanned": 0, "hits": [], "errors": [], "skipped": "not a git repository"}
    compiled: list[tuple[str, re.Pattern[str]]] = []
    for t in terms:
        if len(t) <= 4 and t.isalnum():
            rx = re.compile(r"(?<![A-Za-z0-9])" + re.escape(t) + r"(?![A-Za-z0-9])", re.IGNORECASE)
        else:
            rx = re.compile(re.escape(t), re.IGNORECASE)
        compiled.append((t, rx))
    hits: list[dict] = []
    errors: list[str] = []
    scanned = 0
    for raw_path in ls.stdout.split(b"\x00"):
        path_str = raw_path.decode("utf-8", errors="replace").replace("\\", "/").strip()
        if not path_str or path_str.startswith("contexts/") or path_str in ignore:
            continue
        file_path = base / path_str
        if not file_path.is_file():
            continue
        try:
            raw = file_path.read_bytes()
        except OSError:
            continue
        if b"\x00" in raw[:8192]:
            continue
        scanned += 1
        text = raw.decode("utf-8", errors="replace")
        for lineno, line in enumerate(text.splitlines(), 1):
            seen_terms: set[str] = set()
            for term, rx in compiled:
                if term in seen_terms:
                    continue
                if rx.search(line):
                    seen_terms.add(term)
                    hits.append({"path": path_str, "line": lineno, "term": term})
                    errors.append(f"privacy: {path_str}:{lineno} contains sensitive context term {term!r}")
    return {"ok": not errors, "terms": terms, "scanned": scanned, "hits": hits, "errors": errors}


def upstream_ref(repo: str, up: dict) -> str:
    """The ref an upstream is compared against: `origin/<branch>` when the context names the branch, else the
    tracking branch of the checkout (`@{u}`), else HEAD (a repository without a remote)."""
    if up.get("branch"):
        return f"origin/{up['branch']}"
    tracking = git_out(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    return tracking or "HEAD"


def upstream_check(ctx: dict | None, fetch: bool = False) -> list[str]:
    """[upstream.<name>]: an outside repository the context summarizes (e.g. the team's code guide). Warns when the
    remote has commits after `synced` (the copies in the context fell behind) and when the local checkout is behind
    the remote (agents that read its files read old rules). `fetch` refreshes the remote ref first."""
    warnings = []
    for name, up in (ctx or {}).get("upstream", {}).items():
        repo, synced, covers = up.get("repo", ""), up.get("synced", ""), ", ".join(up.get("covers", [])) or "context"
        if not Path(repo).is_dir():
            warnings.append(f"upstream {name}: {repo} does not exist on this machine (cannot check {covers})")
            continue
        if fetch:
            try:
                fetched = subprocess.run(["git", "-C", repo, "fetch", "--quiet"], capture_output=True, text=True,
                                         encoding="utf-8", errors="replace", timeout=60)
                if fetched.returncode:
                    warnings.append(f"upstream {name}: `git fetch` failed in {repo} (network/VPN?) — compared with "
                                    f"the last fetched state")
            except subprocess.TimeoutExpired:
                warnings.append(f"upstream {name}: `git fetch` timed out in {repo} — compared with the last fetched "
                                f"state")
        ref = upstream_ref(repo, up)
        if not synced:
            warnings.append(f"upstream {name}: `synced` is missing (the commit of {repo} that {covers} reflects)")
        else:
            log = git_proc(repo, "log", "--format=%h %ad %s", "--date=short", f"{synced}..{ref}")
            if log.returncode:
                warnings.append(f"upstream {name}: the `synced` commit {synced[:10]} does not exist in {repo} "
                                f"(fetch?)")
            elif log.stdout.strip():
                new = log.stdout.strip().splitlines()
                warnings.append(f"upstream {name}: {ref} has {len(new)} commit(s) after {synced[:10]} "
                                f"(e.g. {'; '.join(new[:3])}) — recheck {covers} and update `synced`")
        if ref != "HEAD":
            behind = git_out(repo, "rev-list", "--count", f"HEAD..{ref}")
            if behind and behind != "0":
                warnings.append(f"upstream {name}: the local checkout of {repo} is {behind} commit(s) behind {ref} — "
                                f"whoever reads its files reads old rules; pull it (`git -C {repo} pull --ff-only`)")
    return warnings


def upstream_command(cfg: dict, args: argparse.Namespace) -> int:
    """`context check --upstream`: fetches and checks the active context's upstreams (cheap; run at the start of a
    demand)."""
    ctx = load_context(cfg, Report(quiet=True))
    warnings = upstream_check(ctx, fetch=not args.no_fetch)
    names = list((ctx or {}).get("upstream", {}))
    if args.json:
        print(json.dumps({"ok": not warnings, "upstreams": names, "warnings": warnings}, ensure_ascii=False, indent=2))
        return 0
    if not names:
        print("The active context declares no [upstream.*].")
    for w in warnings:
        print(f"[warn]  {w}")
    if names and not warnings:
        print(f"[ok]    up to date: {', '.join(names)}")
    return 0


def set_active_context(name: str) -> None:
    """Records the active context in state/config.json; aidw.config.toml is not touched (plan v4, C4)."""
    save_config_state({"context": {"active": name}})


def context_command(cfg: dict, catalog: dict, args: argparse.Namespace) -> int:
    action = args.ctx_action
    if action == "check" and args.upstream:
        if args.name and args.name != cfg["context"]["active"]:
            print(f"[error] --upstream checks the active context ({cfg['context']['active'] or 'none'}), "
                  f"not {args.name!r}")
            return 1
        return upstream_command(cfg, args)
    if action == "list":
        items = context_list(cfg)
        if args.json:
            print(json.dumps({"ok": True, "active": cfg["context"]["active"] or None, "contexts": items},
                             ensure_ascii=False, indent=2))
            return 0
        if not items:
            print("No context in contexts/. Create one with `/aidw context create` (or `aidw.py context create`).")
        for c in items:
            mark = "*" if c["active"] else " "
            if not c["ok"]:
                print(f" {mark} {c['name']:<16} [error] {c['error']}")
                continue
            repo = ("own git" + (f", remote {c['remote']}" if c["remote"] else ", no remote")) if c["git"] else \
                "NO git repository"
            print(f" {mark} {c['name']:<16} {c['description']}")
            print(f"   {'':<16} {repo}; systems: {', '.join(c['systems']) or 'none'}; "
                  f"plugin {'installed' if c['plugin_installed'] else 'not installed'}")
        print(f"\nActive: {cfg['context']['active'] or 'none'}")
        return 0
    if action == "check":
        args.name = args.name or cfg["context"]["active"]
        result = context_check(cfg, catalog, args.name, fetch=not args.no_fetch)
    elif action == "create":
        name = args.name.strip().lower()
        if not SLUG_RE.match(name) or name in RESERVED_NAMES:
            result = {"ok": False, "errors": [f"invalid name {name!r} (lowercase, digits and hyphen)"], "warnings": []}
        elif (CONTEXTS_DIR / name).exists():
            result = {"ok": False, "errors": [f"{rel(CONTEXTS_DIR / name)} already exists"], "warnings": []}
        elif args.language and not LANGUAGE_TAG_RE.match(args.language.strip()):
            result = {"ok": False, "errors": [f"invalid language tag {args.language!r} (BCP-47, e.g. en, pt-BR)"],
                      "warnings": []}
        else:
            d = create_context(name, args.description or name, split_answer(args.mcp or ""), split_answer(args.env or ""),
                               language=(args.language or "").strip() or ui_language(cfg))
            result = {"ok": True, "errors": [], "warnings": [], "path": d.as_posix(),
                      "note": "own git repository created (no remote). Fill in context.toml and run "
                              f"`aidw.py context check {name}`."}
    else:  # use
        check = context_check(cfg, catalog, args.name) if args.name else {"ok": True, "errors": [], "warnings": []}
        previous = cfg["context"]["active"]
        open_demands = [d["id"] for d in demand_list(cfg, active_only=True)] if previous != args.name else []
        if open_demands:
            check["warnings"].append(f"active demands in context {previous!r} are paused: {', '.join(open_demands)}")
        if not check["ok"]:
            result = check
        else:
            set_active_context(args.name)
            new_cfg = load_config()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                applied = apply(new_cfg, catalog, dry=False)
                installed = None
                manifest = load_manifest()
                if applied and manifest and not args.skip_install:  # reinstall what is installed, as it is
                    installed = True
                    if manifest.get("plugins"):
                        installed = install(new_cfg, catalog, dry=False, force=False, skip_cli=args.skip_cli)
                    if manifest.get("codex"):
                        installed = install_codex(new_cfg, catalog, dry=False, force=False) and installed
            if not applied:  # the active context never stays pointing to an environment that was not generated
                set_active_context(previous)
            result = {"ok": applied and installed is not False,
                      "errors": [] if applied else [f"apply failed; active context kept as {previous!r}"],
                      "warnings": check["warnings"], "active": args.name or None,
                      "plugin": plugin_name(load_context(new_cfg, Report(quiet=True))) if installed else None,
                      "log_tail": out.getvalue().strip().splitlines()[-3:]}
            if installed is False:
                result["errors"].append("install failed — run `python aidw.py install` to see the error")
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for e in result.get("errors", []):
            print(f"[error] {e}")
        for w in result.get("warnings", []):
            print(f"[warn]  {w}")
        if result["ok"]:
            print(f"[ok]    {action} {args.name or ''}".rstrip() +
                  (f" — {result['note']}" if result.get("note") else "") +
                  (f" — plugin {result['plugin']}; open a new chat" if result.get("plugin") else "") +
                  (" — open a new chat" if action == "use" and not result.get("plugin") else ""))
    return 0 if result["ok"] else 1


# ---------------------------------------------------------------------------
# The context's knowledge base ([knowledge] dir): notes linked by [[links]], an Obsidian vault.
# aidw.py kb show / search / check / index
# ---------------------------------------------------------------------------

# type → folder where the note lives (the order is the index's)
KB_TYPES = {"sistema": "sistemas", "componente": "componentes", "integracao": "integracoes", "conceito": "conceitos",
            "norma": "normas", "ambiente": "ambiente", "decisao": "decisoes", "demanda": "demandas"}
KB_TITLES = {"sistema": "Systems", "componente": "Components", "integracao": "Integrations and contracts",
             "conceito": "Domain concepts", "norma": "Regulations and standards",
             "ambiente": "Environment and operations", "decisao": "Decisions",
             "demanda": "Demands"}
KB_SPECIAL = {"index", "readme"}                     # the generated index and the conventions: outside the note rules
KB_NEEDS_SOURCE = set(KB_TYPES) - {"conceito", "demanda"}
KB_NEEDS_KEYWORDS = {"sistema", "componente", "integracao", "norma", "ambiente"}  # technical notes: searched by identifier
KB_MAX_LINES = 150       # above this, whoever reads the note pays a lot: split it
KB_STALE_DAYS = 180      # note not checked for longer than this: recheck in the code (demand and decision don't age)
WIKILINK_RE = re.compile(r"!?\[\[([^\]|#^]+)(?:[#^][^\]|]*)?(?:\|[^\]]*)?\]\]")
KB_SECRET_RE = re.compile(
    r"\b(password|pwd|senha|secret|client_secret|api_?key)\s*=\s*[^\s;'\"<>{}]{4,}"
    r"|\bbearer\s+[A-Za-z0-9._~+/-]{20,}"
    r"|\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
    r"|\b(data source|server)\s*=[^;\n]+;[^\n]*\b(user id|uid)\s*=", re.I)
KB_CPF_RE = re.compile(r"\b(?!000\.000\.000)\d{3}\.\d{3}\.\d{3}-\d{2}\b")


KB_COLORS = {"sistema": 5012441, "componente": 2860442, "integracao": 15241530, "conceito": 10185944,
             "norma": 12088115, "ambiente": 8034890, "decisao": 14242639, "demanda": 13214247}


def obsidian_config(kb_rel: str, ignore: list[str]) -> dict[str, dict]:
    """graph.json (one color per note type, plus policies and guides; index and READMEs left out) and app.json
    (short `[[name]]` links, excluded folders) of the vault in the context folder."""
    groups = [{"query": f"path:{kb_rel}/{folder}", "color": {"a": 1, "rgb": KB_COLORS[tipo]}}
              for tipo, folder in KB_TYPES.items()]
    groups += [{"query": "path:policies", "color": {"a": 1, "rgb": 12597547}},
               {"query": "path:agents OR path:skills", "color": {"a": 1, "rgb": 7701657}},
               {"query": "path:shared OR path:reference", "color": {"a": 1, "rgb": 11184810}}]
    return {"graph.json": {"search": "-file:index -file:README", "showOrphans": True, "colorGroups": groups,
                           "collapse-color-groups": False, "nodeSizeMultiplier": 1.2, "repelStrength": 12,
                           "linkDistance": 220},
            "app.json": {"newLinkFormat": "shortest", "useMarkdownLinks": False, "alwaysUpdateLinks": True,
                         "userIgnoreFilters": ignore}}


def kb_dir(ctx: dict | None) -> Path | None:
    d = (ctx or {}).get("knowledge", {}).get("dir")
    return ctx["dir"] / d if d else None


def kb_frontmatter(text: str) -> tuple[dict, str]:
    """Simple YAML frontmatter: `key: value`, lists `[a, b]` or as a block (`  - a`, as Obsidian writes them)."""
    text = text.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    meta: dict = {}
    current = None
    for line in text[4:end].splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.lstrip().startswith("- ") and current is not None:
            if not isinstance(meta.get(current), list):
                meta[current] = []
            meta[current].append(line.lstrip()[2:].strip().strip("'\""))
            continue
        key, sep, value = line.partition(":")
        if not sep:
            continue
        current, value = key.strip(), value.strip()
        if value.startswith("[") and value.endswith("]"):
            meta[current] = [v.strip().strip("'\"") for v in value[1:-1].split(",") if v.strip()]
        else:
            meta[current] = value.strip("'\"") if value else []
    return meta, text[end + 4:].lstrip("-").lstrip("\n")


def kb_key(target: str) -> str:
    """`[[sistemas/payments-api.md]]` → `payments-api`: Obsidian finds the note by its name, in any folder."""
    name = target.strip().replace("\\", "/").split("/")[-1]
    return (name[:-3] if name.lower().endswith(".md") else name).strip().lower()


def kb_norm(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


def kb_load(base: Path) -> tuple[dict[str, dict], dict[str, list[str]]]:
    """({key: note}, {repeated key: [paths]}). Folders starting with `.` (the .obsidian) are left out."""
    notes: dict[str, dict] = {}
    dups: dict[str, list[str]] = {}
    for p in sorted(base.rglob("*.md")):
        relp = p.relative_to(base)
        if any(part.startswith(".") for part in relp.parts):
            continue
        meta, body = kb_frontmatter(p.read_text(encoding="utf-8"))
        title = next((ln[2:].strip() for ln in body.splitlines() if ln.startswith("# ")), p.stem)
        links = []
        for m in WIKILINK_RE.finditer(body):
            target = m.group(1)
            if "." in target.split("/")[-1] and not target.lower().endswith(".md"):
                continue  # attachment (image, pdf)
            if kb_key(target) not in links:
                links.append(kb_key(target))
        note = {"key": p.stem.lower(), "path": p, "rel": relp.as_posix(), "meta": meta, "body": body,
                "title": title, "links": links}
        if note["key"] in notes:
            dups.setdefault(note["key"], [notes[note["key"]]["rel"]]).append(note["rel"])
        else:
            notes[note["key"]] = note
    for n in notes.values():
        n["backlinks"] = sorted(k for k, o in notes.items() if n["key"] in o["links"] and k != n["key"])
    return notes, dups


def kb_list(meta: dict, key: str) -> list[str]:
    v = meta.get(key, [])
    return v if isinstance(v, list) else [v] if v else []


def kb_check(ctx: dict | None) -> dict:
    base = kb_dir(ctx)
    if base is None:
        return {"ok": True, "errors": [], "warnings": [], "notes": 0}
    if not base.is_dir():
        return {"ok": False, "errors": [f"[knowledge] dir points to {rel(base)}, which does not exist"], "warnings": [],
                "notes": 0}
    notes, dups = kb_load(base)
    errors = [f"repeated name {k!r}: {', '.join(paths)} (the [[link]] becomes ambiguous)" for k, paths in dups.items()]
    warnings: list[str] = []
    systems = set(ctx.get("systems", {}))
    outside = kb_outside(ctx)
    for key in sorted(set(notes) & set(outside) - KB_SPECIAL):
        warnings.append(f"{notes[key]['rel']}: the name {key!r} also exists in {', '.join(outside[key])} — with the "
                        "vault in the context folder the [[link]] becomes ambiguous in Obsidian; rename the note")
    index = base / "index.md"
    if index.is_file() and index.read_text(encoding="utf-8").replace("\r\n", "\n") != kb_index_text(ctx, notes):
        warnings.append("index.md out of date: run `aidw.py kb index`")
    for n in notes.values():
        if n["key"] in KB_SPECIAL:
            continue
        where, meta = n["rel"], n["meta"]
        tipo = meta.get("tipo")
        if tipo not in KB_TYPES:
            errors.append(f"{where}: invalid `tipo` {tipo!r} (use: {', '.join(KB_TYPES)})")
        elif n["rel"].split("/")[0] != KB_TYPES[tipo]:
            warnings.append(f"{where}: tipo {tipo!r} lives in {KB_TYPES[tipo]}/")
        if not meta.get("resumo"):
            errors.append(f"{where}: `resumo` is missing (one line)")
        if tipo in KB_NEEDS_SOURCE and not kb_list(meta, "fontes"):
            errors.append(f"{where}: `fontes` is missing (where the fact came from)")
        if tipo in KB_NEEDS_KEYWORDS and not kb_list(meta, "palavras-chave"):
            warnings.append(f"{where}: `palavras-chave` is missing (identifiers, config keys, routes, tables and "
                            "synonyms someone would type to find this note)")
        stamp = str(meta.get("atualizado", ""))
        try:
            checked = date.fromisoformat(stamp) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", stamp) else None
        except ValueError:
            checked = None
        if checked is None:
            warnings.append(f"{where}: `atualizado: YYYY-MM-DD` is missing")
        elif tipo not in ("demanda", "decisao") and (date.today() - checked).days > KB_STALE_DAYS:
            warnings.append(f"{where}: last checked on {stamp} (more than {KB_STALE_DAYS} days ago) — "
                            "recheck in the code and update the date")
        size = len(n["path"].read_text(encoding="utf-8").splitlines())
        if size > KB_MAX_LINES:
            warnings.append(f"{where}: {size} lines (suggested maximum {KB_MAX_LINES}) — split into linked notes "
                            "(e.g. one part becomes an integration or a component) so readers pay less")
        unknown = [s for s in kb_list(meta, "sistemas") if s not in systems]
        if unknown:
            errors.append(f"{where}: `sistemas` cites {', '.join(unknown)}, which is not in [systems] of context.toml")
        for target in n["links"]:
            if target not in notes and target not in outside:
                errors.append(f"{where}: broken link [[{target}]]")
        if not [k for k in n["links"] if k not in KB_SPECIAL] and not [k for k in n["backlinks"] if k not in KB_SPECIAL]:
            warnings.append(f"{where}: orphan note (no link to or from another note)")
        text = n["path"].read_text(encoding="utf-8")
        for i, line in enumerate(text.splitlines(), 1):
            if KB_SECRET_RE.search(line):
                errors.append(f"{where}:{i}: looks like a secret (password, token or connection string) — remove it "
                              "from the note")
            elif KB_CPF_RE.search(line):
                warnings.append(f"{where}:{i}: looks like a CPF — personal data does not go into the base")
    for key in sorted(systems):
        if key not in notes or notes[key]["meta"].get("tipo") != "sistema":
            warnings.append(f"system {key!r} has no note (create {KB_TYPES['sistema']}/{key}.md)")
    return {"ok": not errors, "errors": errors, "warnings": warnings, "notes": len(notes)}


def kb_outside(ctx: dict) -> dict[str, list[str]]:
    """The context's other .md files ({name: [paths]}): with the Obsidian vault in the context folder, a note may
    cite a policy or a guide by [[name]]. The base, hidden folders and the demands' state are left out."""
    base, state = kb_dir(ctx), state_dir(ctx)
    found: dict[str, list[str]] = {}
    for p in sorted(ctx["dir"].rglob("*.md")):
        relp = p.relative_to(ctx["dir"])
        if (any(part.startswith(".") for part in relp.parts) or base in p.parents
                or state == p.parent or state in p.parents):
            continue
        found.setdefault(p.stem.lower(), []).append(relp.as_posix())
    return found


def kb_index(ctx: dict) -> Path:
    path = kb_dir(ctx) / "index.md"
    path.write_text(kb_index_text(ctx, kb_load(kb_dir(ctx))[0]), encoding="utf-8", newline="\n")
    return path


def kb_index_text(ctx: dict, notes: dict[str, dict]) -> str:
    """index.md: the notes by type, with their summary, and the glossary of the concepts (field `evitar`)."""
    readme = (kb_dir(ctx) / "README").relative_to(ctx["dir"]).as_posix()  # a path: there are other READMEs in the vault
    lines = ["---", "tipo: indice", f"resumo: Map of the knowledge base of context {ctx['name']}.", "---", "",
             f"# Knowledge base — {ctx['description']}", "",
             f"<!-- Generated by `python aidw.py kb index`; do not edit. Conventions: [[{readme}|README]]. -->", ""]
    for tipo, title in KB_TITLES.items():
        group = sorted((n for n in notes.values() if n["meta"].get("tipo") == tipo),
                       key=lambda n: n["key"], reverse=(tipo == "demanda"))
        if not group:
            continue
        lines += [f"## {title} ({len(group)})", ""]
        lines += [f"- [[{n['key']}]] — {n['meta'].get('resumo', '')}".rstrip(" —") for n in group]
        lines.append("")
    glossary = sorted((n for n in notes.values() if n["meta"].get("tipo") == "conceito"), key=lambda n: n["key"])
    if any(kb_list(n["meta"], "evitar") for n in glossary):
        lines += ["## Glossary", "", "| Term | Do not use |", "|---|---|"]
        lines += [f"| [[{n['key']}\\|{n['title']}]] | {', '.join(kb_list(n['meta'], 'evitar')) or '—'} |"
                  for n in glossary]
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def kb_find(notes: dict[str, dict], name: str) -> dict | None:
    """By file name, system key, path, alias or title."""
    key = kb_key(name)
    if key in notes:
        return notes[key]
    wanted = kb_norm(name.strip())
    for n in notes.values():
        if wanted in {kb_norm(a) for a in kb_list(n["meta"], "aliases")} | {kb_norm(n["title"])}:
            return n
    return None


def kb_brief(n: dict) -> dict:
    return {"key": n["key"], "path": n["path"].as_posix(), "tipo": n["meta"].get("tipo"),
            "resumo": n["meta"].get("resumo", "")}


def kb_search(notes: dict[str, dict], term: str, limit: int = 15) -> list[dict]:
    """Notes that have all the words (accent- and case-insensitive); title, alias and name weigh more."""
    words = [kb_norm(w) for w in term.split() if w.strip()]
    hits = []
    for n in notes.values():
        if n["key"] == "index":
            continue
        raw = n["path"].read_text(encoding="utf-8").replace("\r\n", "\n")
        text = kb_norm(raw)
        if not words or not all(w in text for w in words):
            continue
        head = kb_norm(" ".join([n["key"], n["title"], *kb_list(n["meta"], "aliases"),
                                 *kb_list(n["meta"], "palavras-chave")]))
        score = sum(text.count(w) for w in words) + 20 * sum(w in head for w in words)
        lines = [(i, ln.strip()) for i, ln in enumerate(raw.splitlines(), 1)
                 if any(w in kb_norm(ln) for w in words) and not ln.startswith("---")]
        hits.append({**kb_brief(n), "score": score,
                     "lines": [{"line": i, "text": t[:200]} for i, t in lines[:4]]})
    return sorted(hits, key=lambda h: -h["score"])[:limit]


# Headings read from the demand artifacts: the English one and the old Portuguese ones.
KB_SECTION_RE = re.compile(r"^##\s+(?:Knowledge base|Knowledge|Base de conhecimento|Conhecimento)\s*$", re.M | re.I)
DECISIONS_RE = re.compile(r"^##\s+(?:Decisions made|Decisions taken|Decis(?:ões|oes) tomadas)\s*$", re.M | re.I)
CHECKLIST_CANDIDATE_RE = re.compile(r"^##\s+(?:Checklist candidate|Candidat[ao] ao checklist|Regra candidata)\s*$",
                                    re.M | re.I)


# The answered questions of a survey, a refinement or an explanation: the `**Answered on <dd/mm>**` group of its
# open questions (survey-, refine-, explain-), one line each with the answer and who decided.
ANSWERED_FILE_RE = re.compile(r"^(?:survey|refine|explain)-.*\.md$", re.I)
ANSWERED_GROUP_RE = re.compile(r"^\s*\*\*(?:Answered|Respondidas?)\b[^*]*\*\*\s*$", re.I)


def answered_questions(text: str) -> str:
    """Every `**Answered on …**` / `**Respondidas em …**` group: its title and its lines, up to the next bold group
    line or heading."""
    out: list[str] = []
    inside = False
    for line in text.split("\n"):
        if ANSWERED_GROUP_RE.match(line):
            inside = True
            out.append(line.strip())
            continue
        if inside and (line.startswith("#") or re.match(r"^\s*\*\*[^*]+\*\*\s*$", line)):
            inside = False
        if inside and line.strip():
            out.append(line.rstrip())
    return "\n".join(out)


def md_section(text: str, heading: re.Pattern) -> str:
    """The body of the `## …` section that matches `heading`, up to the next `## ` (or the end)."""
    m = heading.search(text)
    if not m:
        return ""
    rest = text[m.end():]
    nxt = re.search(r"^##\s", rest, re.M)
    return (rest[:nxt.start()] if nxt else rest).strip()


# Effort of a demand, for the calibration of the survey's rubric (`kb collect` → `/aidw:done`)
EFFORT_DEV_START = {"EXPLORE", "PLAN", "IMPLEMENT"}       # the development starts at one of these
EFFORT_PR = {"PR", "CODE_REVIEW"}                                  # the PR is open
EFFORT_OUTSIDE = {"CODE_REVIEW", "QA_TEST", "UX_VALIDATION"}       # with the team, the QA or the UX
EFFORT_NOT_DEV = {"UNDERSTAND", "ESTIMATE", "FINAL_REVIEW", "DONE", *EFFORT_OUTSIDE}
SURVEY_LABEL_RE = re.compile(r"survey|levantamento", re.I)


def md_table(text: str) -> list[dict[str, str]]:
    """The rows of the first Markdown table of `text`, as {lowercased header: cell}."""
    rows, header = [], None
    for line in text.replace("\r\n", "\n").split("\n"):
        if not line.startswith("|"):
            if header:
                break
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if header is None:
            header = [c.lower() for c in cells]
        elif not set("".join(cells)) <= set("-: "):
            rows.append(dict(zip(header, cells)))
    return rows


def cell(row: dict[str, str], *names: str) -> str:
    return next((row[n] for n in names if n in row), "")


def seconds(text: str) -> int:
    m = re.search(r"(\d+)\s*s\b", text)
    return int(m.group(1)) if m else 0


def demand_effort(folder: Path) -> dict | None:
    """What a surveyed demand took to reach the PR, from what the flow already records — the steps with their time
    (`demand.json`), the agents' durations (metrics.md) and the orchestrator's turns by step
    (orchestrator-metrics.md) — next to the survey's estimate. None when the demand had no survey or never got to
    development."""
    survey = next(iter(sorted(folder.glob("survey-*.md"))), None)
    try:
        history = json.loads((folder / "demand.json").read_text(encoding="utf-8")).get("history") or []
    except (OSError, ValueError):
        return None
    if not survey or not history:
        return None
    steps = [h.get("step", "") for h in history]
    # the development starts after the survey closed (DONE, or FINAL_REVIEW, before the first plan or implementation):
    # an exploration of the survey's open questions does not count
    after = max((i for i, s in enumerate(steps) if s == "ESTIMATE"), default=-1)
    build = next((i for i in range(after + 1, len(steps)) if steps[i] in EFFORT_DEV_START - {"EXPLORE"}), None)
    if build is None:
        return None
    closed = max((i for i in range(after, build) if steps[i] in ("DONE", "FINAL_REVIEW")), default=after)
    start = next(i for i in range(closed + 1, build + 1) if steps[i] in EFFORT_DEV_START)
    pr = next((i for i in range(start, len(steps)) if steps[i] in EFFORT_PR), None)
    when = [str(h.get("at", "")) for h in history]
    end = pr if pr is not None else len(steps) - 1
    days = sorted({w[:10] for w in when[start:end + 1] if w})
    after_pr = steps[pr + 1:] if pr is not None else []
    returns = sum(1 for a, b in zip(steps[pr:] if pr is not None else [], after_pr)
                  if a in EFFORT_OUTSIDE and b not in EFFORT_OUTSIDE | {"DONE"})
    # the agents: rows from the development's first day, without the survey's own exploration
    dev_day, pr_day = when[start][:10], when[end][:10]
    agents_to_pr = agents_after = 0
    metrics = folder / "metrics.md"
    rows = md_table(metrics.read_text(encoding="utf-8")) if metrics.exists() else []
    for r in rows:
        day = cell(r, "date", "data")[:10]
        if day < dev_day or SURVEY_LABEL_RE.search(cell(r, "label")):
            continue
        secs = seconds(cell(r, "duration", "duração"))
        if pr is not None and day > pr_day:
            agents_after += secs
        else:
            agents_to_pr += secs
    # the orchestrator: its turns by step, only the development's steps (the survey's and the outside ones apart)
    orch, measured = 0, False
    om = folder / ORCH_METRICS
    if om.exists():
        text = om.read_text(encoding="utf-8")
        m = re.search(r"^##\s+(?:By step|Por etapa)\s*$", text, re.M)
        measured = bool(m)
        for r in md_table(text[m.end():]) if m else []:
            if cell(r, "step", "etapa") not in EFFORT_NOT_DEV:
                orch += seconds(cell(r, "duration", "duração"))
    est = survey.read_text(encoding="utf-8")
    sp = (re.search(r"\*\*Story points:?\*\*:?\s*\**\s*(\d+)", est) or re.search(r"(\d+)\s*SP\b", est))
    hours = re.search(r"\|\s*\**Total dev\**\s*\|\s*\**([^|*\n]+)", est, re.I)
    return {
        "survey": survey.name,
        "estimate_sp": int(sp.group(1)) if sp else None,
        "estimate_total": hours.group(1).strip() if hours else "",
        "pr_reached": pr is not None,
        "dev_start": when[start], "pr_at": when[pr] if pr is not None else "",
        "days_to_pr": len(days),
        "agents_hours_to_pr": round(agents_to_pr / 3600, 1),
        "agents_hours_after_pr": round(agents_after / 3600, 1),
        "orchestrator_hours_dev": round(orch / 3600, 1),
        "orchestrator_measured": measured,
        "review_rounds": steps[start:end + 1].count("REVIEW"),
        "fix_rounds": steps[start:end + 1].count("CODER_FIX"),
        "returns_after_pr": returns,
    }


def effort_lines(e: dict) -> list[str]:
    to_pr = (f"PR on {e['pr_at'][:10]}, {e['days_to_pr']} working day(s) with activity from {e['dev_start'][:10]}"
             if e["pr_reached"] else f"no PR yet; {e['days_to_pr']} day(s) with activity from {e['dev_start'][:10]}")
    orch = (f"{e['orchestrator_hours_dev']} h" if e["orchestrator_measured"]
            else "not measured (no turns by step in orchestrator-metrics.md)")
    return [
        "## Effort (calibration of the survey)", "",
        f"- **Survey ({e['survey']}):** {e['estimate_sp'] or '?'} SP · {e['estimate_total'] or '?'}",
        f"- **To the PR:** {to_pr}",
        f"- **Agents:** {e['agents_hours_to_pr']} h to the PR, {e['agents_hours_after_pr']} h after it",
        f"- **Orchestrator (development steps):** {orch}",
        f"- **Rounds:** {e['review_rounds']} review(s), {e['fix_rounds']} fix(es) to the PR; "
        f"{e['returns_after_pr']} return(s) from code review, QA or UX",
        "",
        "`/aidw:done` turns this into a row of the *Calibration* table of the context's estimation rubric.", "",
    ]


def kb_collect(ctx: dict | None, demand: str, out) -> int:
    """Gathers in a single file what the demand learned, so /aidw:done starts from it instead of rereading every
    artifact: the *Knowledge base* sections of the agents' reports, the `learnings-<id>.md` (what was born in the
    chat), the notes the summary cited, the plan's decisions and the answered questions of a survey, a refinement or
    an explanation. Writes `collect-<id>.md` in the demand folder."""
    folder = state_dir(ctx) / demand
    if not folder.is_dir():
        return out({"ok": False, "errors": [f"demand folder does not exist: {folder.as_posix()}"]},
                   [f"[error] demand folder does not exist: {folder.as_posix()}"])
    skip = ("collect-", "metrics.md", ORCH_METRICS)
    files = sorted(f for f in folder.glob("*.md") if not f.name.startswith(skip))
    parts: list[str] = []
    sources: list[str] = []
    for f in files:
        text = f.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        kind = artifact_kind(f.name)
        if kind == "learnings-":
            body = text.strip()
        elif kind == "summary-":
            body = md_section(text, KB_SECTION_RE)
            body = f"(notes cited by the summary)\n{body}" if body else ""
        elif kind == "plan-" and not re.search(r"-v\d+\.md$", f.name):
            found = [x for x in (md_section(text, DECISIONS_RE), md_section(text, KB_SECTION_RE)) if x]
            body = "\n\n".join(found)
        else:
            found = [md_section(text, KB_SECTION_RE)]
            candidate = md_section(text, CHECKLIST_CANDIDATE_RE)
            if candidate:
                found.append(f"(checklist candidate — an escape the review could have caught)\n{candidate}")
            if ANSWERED_FILE_RE.match(f.name):
                answered = answered_questions(text)
                if answered:
                    found.append(f"(questions answered by product, the Tech Lead or another team — decisions)\n{answered}")
            body = "\n\n".join(x for x in found if x)
        if body:
            parts += [f"## {f.name}", "", body, ""]
            sources.append(f.name)
    effort = demand_effort(folder)
    if effort:
        parts += effort_lines(effort)
        sources.append("effort")
    target = folder / f"collect-{demand}.md"
    header = [f"# What demand {demand} learned", "",
              "Generated by `aidw.py kb collect` for `/aidw:done`: only the *Knowledge base* and *Checklist candidate* "
              "sections of the reports, "
              "the `learnings`, the summary's notes, the plan's decisions and the answered questions. Open the whole artifact only when a fact "
              "needs more context.", ""]
    target.write_text("\n".join(header + (parts or ["Nothing recorded in the demand's artifacts.", ""])),
                      encoding="utf-8", newline="\n")
    return out({"ok": True, "path": target.as_posix(), "sources": sources, "effort": effort},
               [f"[ok]    {target.as_posix()} — {len(sources)} source(s): {', '.join(sources) or 'none'}"])


def kb_command(cfg: dict, args: argparse.Namespace) -> int:
    ctx = load_context(cfg, Report(quiet=True))
    base = kb_dir(ctx)
    action = args.kb_action

    def out(result: dict, text: list[str]) -> int:
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print("\n".join(text))
        return 0 if result.get("ok", True) else 1

    if action == "collect":
        return kb_collect(ctx, args.demand, out)
    if base is None or not base.is_dir():
        why = ("no active context" if not ctx else
               f"context {ctx['name']} has no [knowledge] dir" if base is None else f"{rel(base)} does not exist")
        return out({"ok": False, "errors": [f"knowledge base unavailable: {why}"]},
                   [f"[error] knowledge base unavailable: {why}"])
    if action == "check":
        r = kb_check(ctx)
        return out(r, [*(f"[error] {e}" for e in r["errors"]), *(f"[warn]  {w}" for w in r["warnings"]),
                       f"[{'ok' if r['ok'] else 'error'}]    {r['notes']} notes in {rel(base)}"])
    if action == "index":
        path = kb_index(ctx)
        return out({"ok": True, "path": path.as_posix()}, [f"[ok]    {rel(path)} regenerated"])
    notes, _ = kb_load(base)
    if action == "search":
        term = " ".join(args.term)
        hits = kb_search(notes, term, args.limit)
        text = [f"{len(hits)} note(s) for {term!r} in {rel(base)}"]
        for h in hits:
            text.append(f"\n[[{h['key']}]] ({h['tipo']}) — {h['resumo']}\n  {h['path']}")
            text += [f"  {ln['line']:>4}: {ln['text']}" for ln in h["lines"]]
        return out({"ok": True, "term": term, "hits": hits}, text)
    note = kb_find(notes, args.name)
    if note is None:
        hits = kb_search(notes, args.name, 5)
        sug = ", ".join(f"[[{h['key']}]]" for h in hits) or "none"
        return out({"ok": False, "errors": [f"note {args.name!r} not found"], "suggestions": hits},
                   [f"[error] note {args.name!r} not found. Similar: {sug}"])
    outside = kb_outside(ctx)

    def target(k: str) -> dict:
        if k in notes:
            return kb_brief(notes[k])
        if k in outside:  # policy, guide, agent: a context file outside the base
            return {"key": k, "outside": [(ctx["dir"] / p).as_posix() for p in outside[k]]}
        return {"key": k, "missing": True}

    links = [target(k) for k in note["links"]]
    back = [kb_brief(notes[k]) for k in note["backlinks"] if k not in KB_SPECIAL]
    result = {"ok": True, **kb_brief(note), "meta": note["meta"], "links": links, "backlinks": back}
    if not args.json:
        def item(b: dict) -> str:
            if b.get("missing"):
                return f"- [[{b['key']}]] — BROKEN"
            if b.get("outside"):
                return f"- [[{b['key']}]] (context, outside the base) — `{b['outside'][0]}`"
            resumo = b["resumo"] if len(b["resumo"]) <= 110 else b["resumo"][:107].rstrip() + "…"
            return f"- [[{b['key']}]] ({b['tipo'] or '—'}) {resumo} — `{notes[b['key']]['rel']}`"
        body = note["path"].read_text(encoding="utf-8").replace("\r\n", "\n").rstrip()
        if args.brief:  # only the note: its links are already in its text; of who cites it, only the count
            print("\n".join([f"<!-- {note['path'].as_posix()} -->", body, "",
                              f"(cited by {len(back)} note(s): `kb show {note['key']}` lists them)"]))
            return 0
        text = [f"<!-- {note['path'].as_posix()} (paths below relative to {base.as_posix()}) -->", body, "",
                f"## Links of this note ({len(links)})"]
        text += [item(l) for l in links] or ["- none"]
        text += ["", f"## Cited by ({len(back)})"]
        text += [item(b) for b in back] or ["- nobody"]
        print("\n".join(text))
        return 0
    return out(result, [])


# ---------------------------------------------------------------------------
# Delegate: one headless agent per task
# ---------------------------------------------------------------------------

def final_json(text: str) -> dict | None:
    """The agent's final JSON: the top-level object with `state` that ends last
    (inner items, like those of `operations`, do not count)."""
    decoder = json.JSONDecoder()
    found = []
    for m in re.finditer(r"\{", text):
        try:
            obj, end = decoder.raw_decode(text, m.start())
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            found.append((m.start(), end, obj))
    top = [f for f in found if not any(o[0] < f[0] and f[1] <= o[1] for o in found)]
    with_state = [f for f in top if "state" in f[2]]
    pick = (with_state or top)
    return max(pick, key=lambda f: f[1])[2] if pick else None


def fmt_window(w: dict | None, fmt: str) -> str:
    if w and w.get("stale"):
        return "no current data"
    if not w or w.get("pct") is None:
        return "?"
    when = f" (resets {datetime.fromtimestamp(w['resets_at']).strftime(fmt)})" if w.get("resets_at") else ""
    return f"{w['pct']:.0f}%{when}"


def claude_limits(events: list[dict]) -> str:
    for e in reversed(events):
        if e.get("type") == "rate_limit_event":
            windows = (e.get("rate_limit_info") or {}).get("unifiedWindows") or {}
            out = {}
            for key, name in (("five_hour", "5h"), ("seven_day", "week")):
                w = windows.get(key) or {}
                if w.get("utilization") is not None:
                    out[name] = {"pct": round(w["utilization"] * 100), "resets_at": w.get("resetsAt")}
            if out:
                return (f"Claude 5h {fmt_window(out.get('5h'), '%H:%M')} · week "
                        f"{fmt_window(out.get('week'), '%d/%m %H:%M')}")
    return "Claude limits ?"


def codex_limits() -> str:
    """ChatGPT plan windows from the most recent event of the Codex sessions."""
    root = CODEX_HOME / "sessions"
    try:
        files = sorted(root.rglob("*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)[:3]
    except OSError:
        return "Codex limits ?"
    for f in files:
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()[-400:]
        except OSError:
            continue
        for line in reversed(lines):
            if '"rate_limits"' not in line:
                continue
            try:
                payload = json.loads(line).get("payload") or {}
            except json.JSONDecodeError:
                continue
            rl = payload.get("rate_limits") or (payload.get("info") or {}).get("rate_limits")
            if not rl:
                continue
            parts = []
            for key in ("primary", "secondary"):
                w = rl.get(key) or {}
                if w.get("used_percent") is None:
                    continue
                minutes = w.get("window_minutes") or 0
                name = {300: "5h", 10080: "week", 43200: "month"}.get(minutes, f"{minutes // 60}h")
                stale = bool(w.get("resets_at")) and w["resets_at"] < time.time()
                parts.append(f"{name} " + fmt_window({"pct": w["used_percent"], "resets_at": w.get("resets_at"),
                                                      "stale": stale}, "%H:%M" if name == "5h" else "%d/%m %H:%M"))
            if parts:
                plan = f" ({rl['plan_type']})" if rl.get("plan_type") else ""
                return f"Codex{plan} " + " · ".join(parts)
    return "Codex limits ?"


def append_metrics(demand: Path, row: dict) -> None:
    f = demand / "metrics.md"
    head = ("| Date | Agent | Model | Effort | Label | State | Turns or tools | Duration | Input tokens "
            "(with cache) | Output tokens | Cost (USD) | Plan limits | Level | Signals |\n"
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|\n")
    cost = f"{row['cost_usd']:.4f}" if row["cost_usd"] is not None else "—"
    level = row.get("level") or "—"
    signals = row.get("signals") or "—"
    if isinstance(signals, list):
        signals = ", ".join(signals) or "—"

    def num(v) -> str:
        return f"{v:,}" if isinstance(v, int) else "—"

    line = (f"| {row['date']} | {row['agent']} | {row['model']} | {row['effort'] or '—'} | "
            f"{row['label']} | {row['state']} | {num(row['turns'])} | {row['duration_s']}s | "
            f"{num(row['tokens_in'])} | {num(row['tokens_out'])} | {cost} | {row['limits']} | "
            f"{level} | {signals} |\n")
    if not f.exists():
        f.write_text("# Demand metrics\n\nReal usage of each delegation (recorded by "
                     "`aidw.py delegate` or `aidw.py record`). For Claude's native subagent, the input "
                     "is the total tokens and the output is —.\n\n" + head, encoding="utf-8", newline="\n")
    elif not f.read_bytes().endswith(b"\n"):
        line = "\n" + line  # file edited by hand without the trailing newline
    with f.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(line)


def recorded_by_mod(demand: Path, row: dict) -> dict | None:
    """The delegation the aidw-mods mod already recorded (with the numbers) among the last lines of metrics.md: a
    `record` without numbers would repeat the line, empty. Returns its turns, duration and tokens."""
    f = demand / "metrics.md"
    if not f.exists():
        return None
    text = f.read_text(encoding="utf-8")
    rows = [r for r in text.splitlines() if r.startswith("| 2")][-3:]
    for r in reversed(rows):
        c = [x.strip() for x in r.strip().strip("|").split("|")]
        if len(c) >= 9 and c[0] == row["date"] and c[1] == row["agent"] and c[4] == row["label"] and c[8] != "—":
            num = lambda v: int(v.replace(",", "")) if v.replace(",", "").isdigit() else None
            return {"turns": num(c[6]), "duration_s": num(c[7].rstrip("s")) or 0, "tokens_in": num(c[8])}
    return None


# API price in US$ per million tokens (input, output, cache read), by model id prefix; the first one that matches
# wins. Cache writes cost 2× the input (1h TTL, the Claude Code chat's). A yardstick of the weight on the plan limit,
# not the bill: a subscription has no per-token charge.
API_PRICES = (("claude-opus-5-5", 4, 20, 0.2), ("claude-opus", 5, 25, 0.5), ("claude-sonnet-4", 3, 15, 0.3),
              ("claude-sonnet", 2, 10, 0.2), ("claude-haiku-5-5", 0.1, 0.5, 0.01), ("claude-haiku", 1, 5, 0.1))
ORCH_METRICS = "orchestrator-metrics.md"
# The mods read these tables by position, not by column name.
ORCH_COLS = ("Session", "Started", "Updated", "Model", "Turns", "Duration", "Input", "Cache written",
             "Cache read", "Output", "Equiv. cost (USD)")
STEP_COLS = ("Step", "Turns", "Duration", "Input", "Cache written", "Cache read", "Output", "Equiv. cost (USD)")
NO_STEP = "NO_STEP"   # turns before any step was recorded


def api_cost(model: str, tokens_in: int, cache_write: int, cache_read: int, tokens_out: int) -> float | None:
    price = next((p for p in API_PRICES if model.startswith(p[0])), None)
    if price is None:
        return None
    _, inp, out, read = price
    return (tokens_in * inp + cache_write * inp * 2 + cache_read * read + tokens_out * out) / 1_000_000


def record_orchestrator(args: argparse.Namespace) -> int:
    """Adds one turn of the main chat (the orchestrator) to the session-and-model row of the orchestrator metrics
    file."""
    f = Path(args.demand).resolve() / ORCH_METRICS
    session, model = args.session[:8], args.model or "?"
    rows: list[list[str]] = []
    steps: list[list[str]] = []
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) == len(ORCH_COLS) and re.fullmatch(r"[0-9a-f-]{4,}", cells[0]):
                rows.append(cells)
            elif len(cells) == len(STEP_COLS) and re.fullmatch(r"[A-Z][A-Z_]*", cells[0]):
                steps.append(cells)

    def num(s: str) -> int:
        return int(re.sub(r"\D", "", s) or 0)

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    row = next((r for r in rows if r[0] == session and r[3] == model), None)
    if row is None:
        row = [session, now, now, model, "0", "0s", "0", "0", "0", "0", "—"]
        rows.append(row)
    sums = [num(row[4]) + 1, num(row[5]) + round((args.duration_ms or 0) / 1000), num(row[6]) + args.input,
            num(row[7]) + args.cache_write, num(row[8]) + args.cache_read, num(row[9]) + args.output]
    cost = api_cost(model, *sums[2:])
    f.parent.mkdir(parents=True, exist_ok=True)
    row[2:] = [now, model, str(sums[0]), f"{sums[1]}s", *(f"{n:,}" for n in sums[2:]),
               f"{cost:.2f}" if cost is not None else "—"]
    # per step (the step recorded in demand.json when the turn started): adds each turn's cost on its own model
    step = (args.step or "").strip().upper() or NO_STEP
    srow = next((r for r in steps if r[0] == step), None)
    if srow is None:
        srow = [step, "0", "0s", "0", "0", "0", "0", "—"]
        steps.append(srow)
    turn = (args.input, args.cache_write, args.cache_read, args.output)
    ssums = [num(srow[1]) + 1, num(srow[2]) + round((args.duration_ms or 0) / 1000),
             *(num(srow[3 + i]) + turn[i] for i in range(4))]
    tcost = api_cost(model, *turn)
    prev = None if srow[7] == "—" else float(srow[7].replace(",", "."))
    scost = None if tcost is None and prev is None else (prev or 0) + (tcost or 0)
    srow[1:] = [str(ssums[0]), f"{ssums[1]}s", *(f"{n:,}" for n in ssums[2:]),
                f"{scost:.4f}" if scost is not None else "—"]
    f.write_text("# Orchestrator metrics\n\nUsage of the main chat (the orchestrator) by session and model, added on "
                 "every turn by the aidw-mods mod. The cost is the API-price equivalent (cache written at 2× the input), "
                 "a yardstick of the weight on the plan limit, not the bill. The delegations are in metrics.md.\n\n"
                 "| " + " | ".join(ORCH_COLS) + " |\n|" + "---|" * len(ORCH_COLS) + "\n"
                 + "".join("| " + " | ".join(r) + " |\n" for r in rows)
                 + "\n## By step\n\nThe same turns added up by the demand step they happened in.\n\n"
                 "| " + " | ".join(STEP_COLS) + " |\n|" + "---|" * len(STEP_COLS) + "\n"
                 + "".join("| " + " | ".join(r) + " |\n" for r in steps), encoding="utf-8", newline="\n")
    print(json.dumps({"ok": True, "file": f.as_posix(), "session": session, "model": model, "turns": sums[0],
                      "cost_usd": cost}, ensure_ascii=False))
    return 0


def codex_subagent_usage(task_name: str) -> dict | None:
    """Real tokens, duration and model of the Codex subagent, from its session in ~/.codex/sessions
    (the most recent one whose agent_path ends in /<task_name>)."""
    root = CODEX_HOME / "sessions"
    try:
        files = sorted(root.rglob("*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)[:60]
    except OSError:
        return None
    for f in files:
        try:
            with f.open(encoding="utf-8", errors="replace") as fh:
                meta = json.loads(fh.readline()).get("payload") or {}
                if not str(meta.get("agent_path", "")).endswith("/" + task_name):
                    continue
                lines = fh.readlines()
        except (OSError, json.JSONDecodeError):
            continue
        usage, model, last_ts, turns = {}, None, meta.get("timestamp"), 0
        for line in lines:
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            last_ts = e.get("timestamp") or last_ts
            payload = e.get("payload") or {}
            if e.get("type") == "turn_context":
                model = payload.get("model") or model
                turns += 1
            info = payload.get("info") if isinstance(payload, dict) else None
            if isinstance(info, dict) and info.get("total_token_usage"):
                usage = info["total_token_usage"]
        duration = 0
        try:
            t0 = datetime.fromisoformat(meta["timestamp"].replace("Z", "+00:00"))
            t1 = datetime.fromisoformat(last_ts.replace("Z", "+00:00"))
            duration = round((t1 - t0).total_seconds())
        except (KeyError, AttributeError, ValueError):
            pass
        return {"tokens_in": usage.get("input_tokens", 0),
                "tokens_out": usage.get("output_tokens", 0) + usage.get("reasoning_output_tokens", 0),
                "duration_s": duration, "model": model, "turns": turns or None, "thread": meta.get("id")}
    return None


def record(cfg: dict, catalog: dict, args: argparse.Namespace) -> int:
    """Records a delegation made with a native subagent: metrics.md + header and summary."""
    if getattr(args, "codex_task", None) and cfg["provider"]["name"] != "codex":
        # a Codex delegation (global install) on a machine whose config is Claude's: Codex models and tokens
        cfg = json.loads(json.dumps(cfg))
        cfg["provider"]["name"] = "codex"
    rep = Report(quiet=True)
    ctx = load_context(cfg, rep)
    resolved = resolve(cfg, catalog, ctx, available_skills(ctx, rep), rep)
    routing = load_routing(rep, ctx)
    provider = cfg["provider"]["name"]
    attach_variants(resolved, routing, catalog, rep)
    wanted = slugify(args.agent.rsplit(":", 1)[-1])
    if wanted.startswith(CODEX_NS) and not any(wanted in (r, a["name"]) for r, a in resolved.items()):
        wanted = wanted[len(CODEX_NS):]
    role, effort, model = None, args.effort or "", None
    for r, a in resolved.items():
        if r == ORCHESTRATOR:
            continue
        if wanted in (r, a["name"]):
            role = r
            break
        for name, v in a["variants"].items():
            if wanted == name:
                role, effort, model = r, effort or v["effort"], v["model"]
                break
        if role:
            break
    if role is None:
        print(json.dumps({"error": f"unknown agent {args.agent!r}"}, ensure_ascii=False))
        return 2
    a = resolved[role]
    demand = Path(args.demand).resolve()
    demand.mkdir(parents=True, exist_ok=True)
    active_route = (load_demand_routes(demand).get("active") or {}).get(role) or {}
    if getattr(args, "model", None):
        req_m = args.model.strip()
        if req_m in catalog:
            model = {**catalog[req_m], "key": req_m}
        else:
            match = next(({**m, "key": k} for k, m in catalog.items()
                          if m.get("model_id") == req_m or m.get("alias") == req_m), None)
            model = match or {"key": req_m, "model_id": req_m, "name": req_m, "label": req_m, "efforts": list(EFFORTS)}
    elif active_route.get("model_id"):
        rm = active_route["model_id"]
        match = next(({**m, "key": k} for k, m in catalog.items()
                      if m.get("model_id") == rm or k == rm), None)
        model = match or {"key": rm, "model_id": rm, "name": rm,
                          "label": active_route.get("model_label") or rm, "efforts": list(EFFORTS)}
    model = model or a["model"]
    if not effort and active_route.get("effort"):
        effort = active_route["effort"]
    if not effort and model.get("efforts"):
        effort = a["effort"]
    if not model.get("efforts"):
        effort = ""
    level = getattr(args, "level", None) or active_route.get("level") or ""
    raw_signals = getattr(args, "signals", None)
    signals = raw_signals if raw_signals is not None else active_route.get("signals") or []
    row = {"date": date.today().isoformat(), "agent": a["name"], "model": model["model_id"],
           "effort": effort, "label": args.label, "state": args.state or "missing_state", "turns": None,
           "duration_s": round((args.duration_ms or 0) / 1000), "tokens_in": args.tokens,
           "tokens_out": None, "cost_usd": None, "limits": "—", "level": level, "signals": signals}
    if args.tool_uses is not None:
        row["turns"] = args.tool_uses  # in the Claude subagent, the column holds the tool calls
    if args.usage_model:  # the mod added up the usage of each subagent response: the equivalent cost at API price
        row["cost_usd"] = api_cost(args.usage_model, args.input, args.cache_write, args.cache_read, args.output)
    if provider == "codex" and args.codex_task:
        usage = codex_subagent_usage(args.codex_task)
        if usage:
            row.update({k: usage[k] for k in ("tokens_in", "tokens_out", "duration_s", "turns")})
            if usage.get("model") and usage["model"] != model["model_id"]:
                row["model"] = usage["model"]
        else:
            rep.warn(f"session of subagent {args.codex_task!r} not found in {CODEX_HOME / 'sessions'}")
        row["limits"] = codex_limits()
    known = recorded_by_mod(demand, row) if args.tokens is None and not args.codex_task else None
    if known:
        row.update(known)
        rep.warn("the aidw-mods mod already recorded this delegation: nothing was written")
    else:
        append_metrics(demand, row)
    real_id = row["model"] != model["model_id"]
    if real_id:  # the Codex session ran on another model: the header shows the real one
        real = next((m for m in catalog.values() if m["model_id"] == row["model"]), {})
        model = {**model, "name": real.get("name", row["model"]), "label": real.get("label", row["model"]),
                 "model_id": row["model"]}
    rec_provider = (getattr(args, "provider", None) or active_route.get("provider") or provider).strip().lower()
    head_model = dict(model)
    if rec_provider != provider and not str(head_model.get("label") or "").startswith(f"{rec_provider}"):
        head_model["label"] = f"{rec_provider} {head_model['model_id']}"
    head = header({**a, "model": head_model}, effort)
    if row["tokens_out"] is None:
        tokens = f"{row['tokens_in']:,} tokens" if row["tokens_in"] is not None else "no usage reported"
    else:
        tokens = f"{row['tokens_in']:,} input tokens + {row['tokens_out']:,} output"
    shown = model["name"] + (f" ({row['model']})" if real_id else "")  # same family, different versions
    parts = [f"{a['display']} ({args.label})", shown, f"effort {effort or '—'}", tokens, f"{row['duration_s']} s"]
    if getattr(args, "host", None):
        parts.append(f"host {args.host}")
    if getattr(args, "t3_task", None):
        parts.append(f"t3:{args.t3_task}")
    if row["limits"] != "—":
        parts.append(row["limits"])
    print(json.dumps({"header": head, "resumo": " | ".join(parts), **row, "provider": rec_provider,
                      "host": getattr(args, "host", None), "t3_task": getattr(args, "t3_task", None),
                      "warnings": rep.warnings},
                     ensure_ascii=False))
    return 0


def debug_dump(demand: Path, name: str, cmd: list[str], proc: subprocess.CompletedProcess) -> None:
    """With AIDW_DEBUG=1, saves the command, the stdout (events) and the stderr of the run in the demand."""
    if not os.environ.get("AIDW_DEBUG"):
        return
    stamp = datetime.now().strftime("%H%M%S")
    (demand / f"debug-{name}-{stamp}.log").write_text(
        "CMD: " + json.dumps(cmd, ensure_ascii=False) + "\n\n--- STDOUT ---\n" + (proc.stdout or "")
        + "\n--- STDERR ---\n" + (proc.stderr or ""), encoding="utf-8", newline="\n")


# ---------------------------------------------------------------------------
# Provider adapters for the cross-provider executor outside T3 (plan v4, D)
# ---------------------------------------------------------------------------

def build_claude_cmd(a: dict, role: str, model: dict, effort: str, prompt: str, args, ctx, cfg, servers,
                     exe: str | None = None) -> tuple[list[str], str, Path | None]:
    settings = {"claudeMdExcludes": [ROOT_CLAUDE_MD_EXCLUDE]}
    profile = RUN_PROFILE.get(role, {})
    cmd = [exe or shutil.which("claude") or "claude", "-p", "--agents", str(CLAUDE_AGENTS_JSON),
           "--agent", a["name"], "--model", model["model_id"], "--output-format", "stream-json", "--verbose",
           "--settings", json.dumps(settings),
           "--permission-mode", profile.get("claude_mode", "default"),
           "--max-turns", str(getattr(args, "max_turns", None) or profile.get("max_turns", 40))]
    if effort:
        cmd += ["--effort", effort]
    if role in READ_ONLY_ROLES:
        cmd += ["--disallowedTools", "Edit,Write,MultiEdit,NotebookEdit"]
    return cmd, prompt, None


def parse_claude_output(stdout: str, stderr: str, returncode: int, duration_s: int,
                        last_file: Path | None = None) -> dict:
    events = []
    for line in stdout.splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    data = next((e for e in reversed(events) if e.get("type") == "result"), None)
    if data is None:
        return {"ok": False, "error": "claude output has no result event", "stderr": stderr[-1500:],
                "stdout": stdout[-800:]}
    u = data.get("usage", {})
    return {
        "ok": not data.get("is_error"), "text": data.get("result") or "", "raw": data,
        "turns": data.get("num_turns", 0),
        "duration_s": round(data.get("duration_ms", duration_s * 1000) / 1000),
        "tokens_in": u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
                     + u.get("cache_read_input_tokens", 0),
        "tokens_out": u.get("output_tokens", 0), "cost_usd": data.get("total_cost_usd", 0.0),
        "denials": [d.get("tool_name", "?") + (f": {json.dumps(d.get('tool_input'), ensure_ascii=False)[:200]}"
                                               if d.get("tool_input") else "")
                    for d in data.get("permission_denials", [])],
        "session": data.get("session_id"), "limits": claude_limits(events),
    }


def run_claude(a: dict, role: str, model: dict, effort: str, prompt: str, args, ctx, cfg=None, servers=None) -> dict:
    cmd, stdin, _ = build_claude_cmd(a, role, model, effort, prompt, args, ctx, cfg or {}, servers or {})
    started = time.time()
    proc = subprocess.run(cmd, input=stdin, cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=args.timeout)
    duration = round(time.time() - started)
    debug_dump(Path(args.demand).resolve(), a["name"], cmd, proc)
    return parse_claude_output(proc.stdout, proc.stderr, proc.returncode, duration)


def codex_git_env(cfg: dict, ctx: dict | None) -> dict[str, str]:
    """The Codex sandbox on Windows runs commands under another identity and git refuses the
    repositories ("dubious ownership"). Allows safe.directory only for the AiDW and project folders,
    and only in the Codex commands (GIT_CONFIG_* variables, without touching .gitconfig)."""
    dirs = [ROOT.as_posix(), *code_dirs(cfg, ctx)]
    values = [d.rstrip("/") + "/*" for d in dirs] + [ROOT.as_posix()]
    env = {"GIT_CONFIG_COUNT": str(len(values))}
    for i, v in enumerate(values):
        env[f"GIT_CONFIG_KEY_{i}"] = "safe.directory"
        env[f"GIT_CONFIG_VALUE_{i}"] = v
    return env


def codex_role_overrides(role: str, ctx: dict | None, servers: dict) -> list[str]:
    """Codex -c: the role's MCPs on, the others off, tools blocked by the context."""
    out = []
    mine = mcp_for_role(servers, role)
    for key, s in servers.items():
        if key in mine:
            out += ["-c", f"mcp_servers.{key}={toml_value(codex_mcp_table(s))}"]
    blocked: dict[str, list[str]] = {}
    ctx_agent = ctx.get("agents", {}).get(role, {}) if ctx else {}
    for t in ctx_agent.get("disallowed_tools", []):
        m = re.fullmatch(r"mcp__([^_]+(?:_[^_]+)*?)__(.+)", t)
        if m:
            blocked.setdefault(m.group(1), []).append(m.group(2))
    for server, tools in blocked.items():
        out += ["-c", f"mcp_servers.{server}.disabled_tools={toml_value(tools)}"]
    return out


def build_codex_cmd(a: dict, role: str, model: dict, effort: str, prompt: str, args, ctx, cfg, servers,
                    exe: str | None = None) -> tuple[list[str], str, Path | None]:
    profile = RUN_PROFILE.get(role, {})
    definition = (GEN_AGENTS_DIR / f"{a['name']}.md").read_text(encoding="utf-8")
    last = Path(args.demand).resolve() / f".last-{a['name']}-{os.getpid()}.txt"
    sandbox = "read-only" if role in READ_ONLY_ROLES else "workspace-write"
    cmd = [exe or shutil.which("codex") or "codex", "exec", "-m", model["model_id"], "-c", "project_doc_max_bytes=0",
           "-s", sandbox, "-C", str(ROOT), "--skip-git-repo-check", "--ephemeral", "--json", "-o", str(last)]
    if effort:
        cmd += ["-c", f'model_reasoning_effort="{effort}"']
    if sandbox == "workspace-write":
        if profile.get("network"):
            cmd += ["-c", "sandbox_workspace_write.network_access=true"]
        write_dirs = [str(Path(args.demand).resolve())]
        if profile.get("write") == "projects":
            write_dirs += [win(d) for d in code_dirs(cfg, ctx)]
        for d in dict.fromkeys(write_dirs):
            if Path(d).is_dir():
                cmd += ["--add-dir", d]
    cmd += codex_role_overrides(role, ctx, servers)
    env = {**({k: str(v) for k, v in ctx.get("env", {}).items()} if ctx else {}), **codex_git_env(cfg, ctx)}
    for k, v in env.items():
        cmd += ["-c", f"shell_environment_policy.set.{k}={toml_value(v)}"]
    cmd.append("-")
    stdin = (f"# Agent definition\n\nThese are your standing instructions for this whole session.\n\n"
             f"{definition}\n\n# Task\n\n{prompt}")
    return cmd, stdin, last


def parse_codex_output(stdout: str, stderr: str, returncode: int, duration_s: int,
                       last_file: Path | None = None) -> dict:
    tokens_in = tokens_out = turns = 0
    thread, failed, messages = None, None, []
    for line in stdout.splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("type") == "thread.started":
            thread = e.get("thread_id")
        elif e.get("type") == "turn.completed":
            turns += 1
            u = e.get("usage") or {}
            tokens_in += u.get("input_tokens", 0)
            tokens_out += u.get("output_tokens", 0) + u.get("reasoning_output_tokens", 0)
        elif e.get("type") in ("turn.failed", "error"):
            failed = (e.get("error") or {}).get("message") or e.get("message") or json.dumps(e)[:300]
        elif (e.get("item") or {}).get("type") == "agent_message":
            messages.append(e["item"].get("text", ""))
    text = last_file.read_text(encoding="utf-8") if last_file and last_file.exists() else (messages[-1] if messages else "")
    if last_file:
        last_file.unlink(missing_ok=True)
    denials = list(dict.fromkeys(m.group(1) for m in re.finditer(r'Rejected\(\\?"(.+?)\\?"\)', stderr)))
    if not text and (failed or returncode != 0):
        return {"ok": False, "error": failed or f"codex exec exited with code {returncode}", "stderr": stderr[-1500:]}
    return {"ok": returncode == 0 and not failed, "text": text, "raw": {"thread_id": thread,
            "returncode": returncode, "error": failed, "stderr_tail": stderr[-4000:]},
            "turns": turns, "duration_s": duration_s,
            "tokens_in": tokens_in, "tokens_out": tokens_out, "cost_usd": None, "denials": denials,
            "session": thread, "limits": codex_limits()}


def run_codex(a: dict, role: str, model: dict, effort: str, prompt: str, args, ctx, cfg, servers) -> dict:
    cmd, stdin, last = build_codex_cmd(a, role, model, effort, prompt, args, ctx, cfg, servers)
    started = time.time()
    proc = subprocess.run(cmd, input=stdin, cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=args.timeout)
    duration = round(time.time() - started)
    debug_dump(Path(args.demand).resolve(), a["name"], cmd, proc)
    return parse_codex_output(proc.stdout, proc.stderr, proc.returncode, duration, last)


def build_gemini_cmd(a: dict, role: str, model: dict, effort: str, prompt: str, args, ctx, cfg, servers,
                     exe: str | None = None) -> tuple[list[str], str, Path | None]:
    """Gemini CLI executor (`gemini -p <prompt> -m <model> --output-format json`; `--approval-mode plan` for
    read-only roles, per plan v4 section D)."""
    definition = (GEN_AGENTS_DIR / f"{a['name']}.md").read_text(encoding="utf-8")
    cmd = [exe or shutil.which("gemini") or "gemini", "-p", "-", "-m", model["model_id"], "--output-format", "json"]
    if role in READ_ONLY_ROLES:
        cmd += ["--approval-mode", "plan"]
    stdin = (f"# Agent definition\n\nThese are your standing instructions for this whole session.\n\n"
             f"{definition}\n\n# Task\n\n{prompt}")
    return cmd, stdin, None


def parse_gemini_output(stdout: str, stderr: str, returncode: int, duration_s: int,
                        last_file: Path | None = None) -> dict:
    raw_txt = stdout.strip()
    data = None
    if raw_txt:
        try:
            data = json.loads(raw_txt)
        except json.JSONDecodeError:
            for line in reversed(raw_txt.splitlines()):
                if line.lstrip().startswith("{"):
                    try:
                        data = json.loads(line)
                        break
                    except json.JSONDecodeError:
                        continue
    if not isinstance(data, dict):
        return {"ok": False, "error": f"gemini output is not valid JSON (exit {returncode})",
                "stderr": stderr[-1500:], "stdout": stdout[-800:]}
    err = data.get("error")
    err_msg = err.get("message") if isinstance(err, dict) else (str(err) if err else None)
    text = str(data.get("response") if data.get("response") is not None else data.get("text") or "")
    tokens_in = tokens_out = turns = 0
    models_stats = (data.get("stats") or {}).get("models") if isinstance(data.get("stats"), dict) else None
    if isinstance(models_stats, dict):
        for ms in models_stats.values():
            if not isinstance(ms, dict):
                continue
            tok = ms.get("tokens") or {}
            tokens_in += int(tok.get("prompt", 0) or 0) + int(tok.get("cached", 0) or 0)
            tokens_out += int(tok.get("candidates", 0) or 0) + int(tok.get("thoughts", 0) or 0)
            turns += int((ms.get("api") or {}).get("totalRequests", 0) or 0)
    elif isinstance(data.get("usage"), dict):
        u = data["usage"]
        tokens_in = int(u.get("input_tokens", 0) or 0)
        tokens_out = int(u.get("output_tokens", 0) or 0)
        turns = int(u.get("turns", 1) or 1)
    if not text and (err_msg or returncode != 0):
        return {"ok": False, "error": err_msg or f"gemini exited with code {returncode}", "stderr": stderr[-1500:]}
    return {"ok": returncode == 0 and not err_msg, "text": text, "raw": data,
            "turns": turns or 1, "duration_s": duration_s,
            "tokens_in": tokens_in, "tokens_out": tokens_out, "cost_usd": None, "denials": [],
            "session": data.get("session_id"), "limits": "—"}


def run_gemini(a: dict, role: str, model: dict, effort: str, prompt: str, args, ctx, cfg, servers) -> dict:
    cmd, stdin, _ = build_gemini_cmd(a, role, model, effort, prompt, args, ctx, cfg, servers)
    started = time.time()
    proc = subprocess.run(cmd, input=stdin, cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=args.timeout)
    duration = round(time.time() - started)
    debug_dump(Path(args.demand).resolve(), a["name"], cmd, proc)
    return parse_gemini_output(proc.stdout, proc.stderr, proc.returncode, duration)


# Uniform provider adapter registry (plan v4, section D): discovery, command builder, parser, executor, install.
ADAPTERS: dict[str, dict] = {
    "claude": {"cli": "claude", "build_cmd": build_claude_cmd, "parse_output": parse_claude_output, "run": run_claude,
               "read_only": "disallowedTools"},
    "codex": {"cli": "codex", "build_cmd": build_codex_cmd, "parse_output": parse_codex_output, "run": run_codex,
              "read_only": "sandbox read-only"},
    "gemini": {"cli": "gemini", "build_cmd": build_gemini_cmd, "parse_output": parse_gemini_output, "run": run_gemini,
               "read_only": "--approval-mode plan"},
}


def delegate(cfg: dict, catalog: dict, args: argparse.Namespace) -> int:
    rep = Report(quiet=True)
    ctx = load_context(cfg, rep)
    skills = available_skills(ctx, rep)
    resolved = resolve(cfg, catalog, ctx, skills, rep)
    routing = load_routing(rep, ctx)
    servers = resolve_mcp(cfg, rep)

    by_name = {a["name"]: r for r, a in resolved.items()}
    role = args.agent if args.agent in resolved else by_name.get(slugify(args.agent))
    a = resolved.get(role) if role else None
    if a is None or role == ORCHESTRATOR or not a["enabled"]:
        valid = ", ".join(x["name"] for r, x in resolved.items() if r != ORCHESTRATOR and x["enabled"])
        rep.error(f"agent {args.agent!r} does not exist, is disabled or is the orchestrator (valid: {valid})")
    task, demand = Path(args.task).resolve(), Path(args.demand).resolve()
    active_route = (load_demand_routes(demand).get("active") or {}).get(role) or {} if role else {}
    provider = (getattr(args, "provider", None) or active_route.get("provider") or cfg["provider"]["name"]).strip().lower()
    if provider not in ADAPTERS:
        rep.error(f"unsupported executor provider {provider!r} (valid: {', '.join(ADAPTERS)})")

    attach_variants(resolved, routing, catalog, rep)
    model = a["model"] if a else {}
    req_model = args.model or (active_route.get("model_id") if active_route.get("provider") == provider else None)
    if a and req_model:
        m = catalog.get(req_model) or next((dict(v, key=k) for k, v in catalog.items()
                                            if v["model_id"] == req_model and v["provider"] == provider), None)
        if m is not None and m["provider"] == provider:
            model = {**m, "key": m.get("key", req_model)}
        elif provider == cfg["provider"]["name"] and args.model:
            rep.error(f"--model {args.model!r} is not a {provider} model of config/models.toml")
        else:
            model = {"key": req_model, "provider": provider, "model_id": req_model,
                     "name": f"{provider.capitalize()} {req_model}", "label": f"{provider} {req_model}",
                     "efforts": list(EFFORTS)}
    elif a and provider != cfg["provider"]["name"]:
        pm = resolve_provider_models(provider, cfg, catalog, chat_provider=cfg["provider"]["name"])
        tier = DEFAULT_AGENTS.get(role, {}).get("tier", "mid")
        tm = pm["tiers"].get(tier)
        if tm:
            model = {"key": tm["model_id"], "provider": provider, "model_id": tm["model_id"],
                     "name": tm["name"], "label": tm["label"], "efforts": tm["efforts"]}
        else:
            rep.error(f"no resolved {provider} model for tier {tier!r} (pass --model or authenticate {provider})")

    effort = args.effort or (active_route.get("effort") if active_route.get("provider") == provider else "") \
        or (a["effort"] if a else "")
    if effort and effort not in EFFORTS:
        rep.error(f"invalid --effort {effort!r} (valid: {', '.join(EFFORTS)})")
    if model and not model.get("efforts"):
        effort = ""
    elif model and effort and effort not in model["efforts"]:
        rep.error(f"{model['name']} does not accept effort {effort!r}")
    if not task.is_file():
        rep.error(f"task file does not exist: {task}")
    adapter = ADAPTERS.get(provider)
    if adapter and not shutil.which(adapter["cli"]):
        rep.error(f"CLI `{adapter['cli']}` not found in PATH")
    gen = GEN_AGENTS_DIR / f"{a['name']}.md" if a else None
    if gen and not gen.exists():
        rep.error(f"{rel(gen)} does not exist — run `python aidw.py apply` (or `install`)")
    if provider == "claude" and not CLAUDE_AGENTS_JSON.exists():
        rep.error(f"{rel(CLAUDE_AGENTS_JSON)} does not exist — run `python aidw.py apply` (or `install`)")
    if rep.errors:
        print(json.dumps({"state": "environment_blocked", "error": "; ".join(rep.errors)}, ensure_ascii=False))
        return 2

    shown = {**a, "model": model}
    head = header(shown, effort)
    label = args.label or task.stem
    effort_txt = f"effort **{effort}**" if effort else "no effort setting"
    wt_path = Path(args.worktree).resolve() if getattr(args, "worktree", None) else None
    wt_line = f" Worktree: `{wt_path.as_posix()}`." if wt_path else ""
    prompt = (f"Model for this task: {model['name']} (`{model_tag(model)}`), {effort_txt}.\n\n"
              f"Your task is in the file `{task.as_posix()}`: read it and execute it. Demand folder: "
              f"`{demand.as_posix()}`.{wt_line} Finish with the JSON of the OUTPUT section of your definition, "
              "with `state`.")
    demand.mkdir(parents=True, exist_ok=True)
    use_guard = bool(wt_path and role in READ_ONLY_ROLES)
    if use_guard:
        guard_snapshot(wt_path, demand, label=f"exec-{a['name']}-{label}")
    try:
        res = adapter["run"](a, role, model, effort, prompt, args, ctx, cfg, servers)
    except subprocess.TimeoutExpired:
        res = {"ok": False, "error": f"timeout of {args.timeout}s"}

    if "text" not in res:
        print(json.dumps({"header": head, "state": "environment_blocked", "agent": a["name"], "provider": provider,
                          "error": res.get("error"), "stderr": res.get("stderr", ""),
                          "stdout": res.get("stdout", "")}, ensure_ascii=False))
        return 1

    guard_res = guard_check(wt_path, demand, label=f"exec-{a['name']}-{label}") if use_guard else None
    base = f"resultado-{a['name']}-{label}"
    (demand / f"{base}.md").write_text(f"{head}\n\n{res['text']}", encoding="utf-8", newline="\n")
    output = final_json(res["text"])
    if guard_res and guard_res.get("changed"):
        state = "agent_wrote"
    else:
        state = (output or {}).get("state") or ("implementation_failed" if not res["ok"] else "missing_state")
    row = {"date": date.today().isoformat(), "agent": a["name"], "model": model["model_id"],
           "effort": effort, "label": label, "state": state, "turns": res["turns"],
           "duration_s": res["duration_s"], "tokens_in": res["tokens_in"], "tokens_out": res["tokens_out"],
           "cost_usd": res["cost_usd"], "limits": res["limits"],
           "level": active_route.get("level") or "", "signals": active_route.get("signals") or []}
    append_metrics(demand, row)
    cost = f"US$ {res['cost_usd']:.2f}" if res["cost_usd"] is not None else "subscription"
    resumo = " | ".join([f"{a['display']} ({label})", model["name"], f"effort {effort or '—'}",
                         f"{res['tokens_in']:,} input tokens + {res['tokens_out']:,} output",
                         f"{res['duration_s']} s", cost, res["limits"]])
    summary = {"header": head, "resumo": resumo, **row, "provider": provider, "output": output,
               "result_file": (demand / f"{base}.md").as_posix(), "denials": res["denials"],
               "session": res["session"], "is_error": (not res["ok"]) or bool(guard_res and guard_res.get("changed")),
               **({"guard": guard_res} if guard_res else {})}
    # The same printed JSON stays on disk: if the chat loses the command output, it reads it from here.
    (demand / f"{base}.json").write_text(json.dumps({**summary, "raw": res["raw"]}, indent=2, ensure_ascii=False),
                                         encoding="utf-8", newline="\n")
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if not summary["is_error"] else 1


# ---------------------------------------------------------------------------
# Doctor and setup
# ---------------------------------------------------------------------------

def run(cmd: list[str], cwd: Path = ROOT) -> str | None:
    exe = shutil.which(cmd[0])
    if not exe:
        return None
    try:
        p = subprocess.run([exe, *cmd[1:]], capture_output=True, text=True, check=True, cwd=cwd,
                           encoding="utf-8", errors="replace", timeout=120)
        return (p.stdout or p.stderr).strip()
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None


def version_tuple(text: str) -> tuple[int, ...]:
    match = re.search(r"\d+(?:\.\d+)+", text or "")
    return tuple(int(x) for x in match.group().split(".")) if match else ()


def env_defined(name: str) -> bool:
    if os.environ.get(name):
        return True
    if IS_WINDOWS:  # user variable defined after this terminal opened
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                return bool(winreg.QueryValueEx(key, name)[0])
        except OSError:
            return False
    return False


def list_mcp_servers(provider: str) -> dict[str, str] | None:
    """{name: status} from `claude mcp list` / `codex mcp list`; None if the CLI fails."""
    out = run([provider, "mcp", "list"])
    if out is None:
        return None
    servers = {}
    for line in out.splitlines():
        line = line.strip()
        if provider == "claude":
            m = re.match(r"^(.+?): (.+) - (.+)$", line)
            if m:
                servers[m.group(1)] = m.group(3)
        else:
            m = re.match(r"^([\w.-]+)\s+(.*)$", line)
            if m and m.group(1).lower() not in ("name", "no"):
                servers[m.group(1)] = m.group(2)
    return servers


def check_mcp(cfg: dict, ctx: dict | None, rep: Report) -> None:
    provider = cfg["provider"]["name"]
    project = resolve_mcp(cfg, Report(quiet=True))
    required = ctx.get("required_mcp", []) if ctx else []
    if any(s["type"] == "stdio" and s["command"] == "npx" for s in project.values()) and not shutil.which("npx"):
        rep.error("npx not found — the local MCPs need Node.js (install Node LTS)")
    if not required and not project:
        return
    servers = list_mcp_servers(provider) if shutil.which(provider) else None
    if servers is None:
        rep.warn(f"could not run `{provider} mcp list`; MCPs not checked")
        return
    if provider == "claude":
        for key, s in project.items():
            status = servers.get(key)
            if status is None:
                rep.warn(f"MCP {key} does not show up in `claude mcp list` — `python aidw.py install --mcp` "
                         "registers it (user scope)")
            elif "connected" in status.lower():
                rep.ok(f"MCP {key} connected")
            elif s.get("auth") == "oauth":
                rep.warn(f"MCP {key} needs authentication: in Claude Code, /mcp → {key} → Authenticate")
            else:
                rep.warn(f"MCP {key} with status {status!r}")
    else:
        for key, s in project.items():
            extra = " (OAuth: `codex mcp login " + key + "`)" if s.get("auth") == "oauth" else ""
            rep.info(f"MCP {key}: register it in Codex (`codex mcp add`) for the agents to use it{extra}")
    hints = ctx.get("mcp", {}) if ctx else {}
    for name in required:
        if name not in servers:
            hint = hints.get(name, {}).get("add" if provider == "claude" else "add_codex") or \
                f"{provider} mcp add {name} -- <command>"
            rep.warn(f"MCP {name!r} not registered in {provider} (required by the context). Register it with:\n"
                     f"            {hint}")
        else:
            rep.ok(f"MCP {name} registered in {provider} (required by the context)")


def claude_login() -> bool | None:
    """Claude Code login from `claude auth status` (JSON); None when it cannot be known."""
    out = run(["claude", "auth", "status"])
    try:
        return bool(json.loads(out).get("loggedIn")) if out else None
    except (json.JSONDecodeError, AttributeError):
        return None


def codex_login() -> bool:
    return "logged in" in (run(["codex", "login", "status"]) or "").lower()


def check_provider(provider: str, cfg: dict, resolved: dict, rep: Report) -> None:
    """A provider's CLI, version and login. The active one is mandatory; the other, optional (informational only)."""
    active = cfg["provider"]["name"] == provider
    heading(f"{PROVIDER_LABEL[provider]} — {'active provider' if active else 'optional'}")
    if not shutil.which(provider):
        hint = INSTALL_HINTS[provider][platform_key()]
        if active:
            rep.error(f"CLI `{provider}` not found — it runs the orchestrator and the agents. "
                      f"Install it with: {hint}")
        else:
            rep.info(f"`{provider}` not installed (optional). To install: {hint}")
        return
    version = run([provider, "--version"]) or "?"
    rep.ok(f"{provider} {version.splitlines()[0]}")
    logged = claude_login() if provider == "claude" else codex_login()
    login_hint = "run `claude` and authenticate" if provider == "claude" else "run `codex login`"
    if logged:
        rep.ok("logged in")
    elif logged is None:
        rep.info("could not confirm the login (`claude auth status`)")
    else:
        (rep.warn if active else rep.info)(f"not logged in — {login_hint}")
    if not active:
        return
    for a in resolved.values():
        need = a["model"].get("min_cli")
        if need and version_tuple(version) < version_tuple(need):
            rep.warn(f"{a['model']['name']} requires {provider} {need}+ (current {version.split()[0]}); "
                     f"run `{provider} update`")
            break
    if provider != "codex":
        return
    available = codex_available_models()
    for a in resolved.values():
        if available and a["model"]["model_id"] not in available:
            rep.warn(f"{a['name']}: {a['model']['model_id']} is not enabled for this account "
                     f"(available: {', '.join(sorted(available))})")
    if cfg["delegation"]["mode"] == "native":
        features = run(["codex", "features", "list"]) or ""
        if re.search(r"^multi_agent_v2\s", features, re.M):
            rep.ok("multi_agent_v2 available (subagents with model and effort per spawn)")
        else:
            rep.error("this Codex version does not have multi_agent_v2 — update Codex or use "
                      '[delegation] mode = "headless"')


def inside_git_repo(path: Path) -> bool:
    return path.is_dir() and run(["git", "-C", str(path), "rev-parse", "--is-inside-work-tree"]) == "true"


def check_folders(cfg: dict, ctx: dict | None, rep: Report, created: tuple[Path, ...] = ()) -> None:
    heading("Folders")
    for path, why in required_folders(cfg, ctx):
        if path.is_dir():
            rep.ok(f"{why}: {path.as_posix()}" + (" (created)" if path in created else ""))
        else:
            rep.warn(f"{why}: {path.as_posix()} does not exist — `setup` creates it")
    root = worktree_root(cfg)
    if inside_git_repo(root):
        rep.warn(f"the worktree root ({root.as_posix()}) is inside a Git repository; "
                 "use a folder outside any repository ([worktree] root)")
    for d in project_dirs(cfg, ctx):
        if Path(d).is_dir():
            rep.ok(f"allowed folder {d}")
        else:
            rep.warn(f"allowed folder {d} does not exist (clone the repositories or adjust the config)")


def pending_apply(cfg: dict, catalog: dict) -> int | None:
    """How many files `apply` would change now; None if the config has errors."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        ok = apply(cfg, catalog, dry=True)
    # Only the report lines ("  [--]    (dry-run) create …"), not the section title.
    return sum(bool(re.match(r"\s+\[[^]]+\]\s+\(dry-run\) ", line))
               for line in out.getvalue().splitlines()) if ok else None


def one_line(msg: str) -> str:
    """A multi-line message (e.g. a warning with the fix command) on a single line, for the summary."""
    return " ".join(part.strip() for part in msg.splitlines() if part.strip())


def doctor(cfg: dict, catalog: dict) -> bool:
    """Checks everything and ends with the verdict: READY or NOT READY (with what is missing)."""
    rep = Report()
    heading("Core")
    rep.ok(f"Python {sys.version.split()[0]}")
    if shutil.which("git"):
        rep.ok(run(["git", "--version"]) or "git")
        if not run(["git", "config", "user.email"]):
            rep.warn("git user.email not configured")
    else:
        rep.error(f"git not found in PATH. Install it with: {INSTALL_HINTS['git'][platform_key()]}")
    if shutil.which("npx"):
        rep.ok(f"Node.js {run(['node', '--version']) or '?'} (npx for the local MCPs)")
    else:
        rep.warn("npx not found — the local MCPs need Node.js. "
                 f"Install it with: {INSTALL_HINTS['npx'][platform_key()]}")

    b = build(cfg, catalog, Report(quiet=True))
    resolved = b["resolved"] if b else {}
    for provider in PROVIDERS:
        check_provider(provider, cfg, resolved, rep)

    heading("Context")
    ctx = load_context(cfg, rep)
    if ctx:
        rep.ok(f"context {ctx['name']}: {ctx['description']}")
        if not (ctx["dir"] / ".git").exists():
            rep.warn(f"context {ctx['name']}: {rel(ctx['dir'])} is not a Git repository")
        if run(["git", "rev-parse", "--is-inside-work-tree"]) is not None:
            if run(["git", "check-ignore", "-q", rel(ctx["dir"])]) is None:
                rep.error(f"{rel(ctx['dir'])} is NOT in the AiDW .gitignore (internal content would leak)")
            else:
                rep.ok(f"{rel(ctx['dir'])} ignored by the AiDW Git")
        for var in ctx.get("required_env", []):
            if env_defined(var):
                rep.ok(f"variable {var} defined")
            else:
                rep.warn(f"variable {var} not defined (needed by context {ctx['name']})")
        for w in upstream_check(ctx, fetch=True):
            rep.warn(w)
        for e in context_code_check(ctx):
            rep.error(e)
        priv = privacy_check(ctx)
        if priv["terms"]:
            if priv["errors"]:
                for e in priv["errors"]:
                    rep.error(e)
            elif not priv.get("skipped"):
                rep.ok(f"privacy: 0 sensitive context term(s) in {priv['scanned']} tracked AiDW file(s)")
    else:
        rep.info("no active work context")

    heading("MCP")
    check_mcp(cfg, ctx, rep)
    check_folders(cfg, ctx, rep)

    if cfg["provider"]["name"] == "claude":
        check_global_install(cfg, catalog, rep)
    if shutil.which("codex") or load_manifest().get("codex"):
        check_codex_install(rep, cfg, catalog)
    if shutil.which("gemini") or load_manifest().get("gemini"):
        check_gemini_install(rep, cfg, catalog)

    heading("Configuration and run-time state (.aidw)")
    h = host_info(cfg)
    rep.info(f"host {h['host']} (provider {h['provider']}) · execution profile {cfg['execution']['profile']} · "
             f"providers {', '.join(execution_providers(cfg))}")
    for hint in config_hints(catalog):
        rep.info(f"config: {hint}")
    pending = pending_apply(cfg, catalog)
    if pending is None:
        rep.error("the configuration has errors — run `python aidw.py apply --dry-run` to see which")
    elif not RUNTIME_FILE.exists():
        rep.warn("run-time state not written yet — run `python aidw.py install` (or `apply`)")
    elif pending:
        rep.warn(f"{pending} item(s) of the run-time state out of date relative to the sources (or leftovers of "
                 "the old project mode at the root) — run `python aidw.py install` (or `apply`)")
    else:
        rep.ok(f"run-time state up to date with the sources ({PROVIDER_LABEL[cfg['provider']['name']]}, "
               f"delegation {cfg['delegation']['mode']})")

    heading("Result")
    if rep.errors:
        print(f"  NOT READY — {len(rep.errors)} error(s) to fix:")
        for msg in rep.errors:
            print(f"    - {one_line(msg)}")
        if rep.warnings:
            print(f"  and {len(rep.warnings)} warning(s):")
    else:
        print("  READY to use" + (f", with {len(rep.warnings)} warning(s):" if rep.warnings else "."))
    for msg in rep.warnings:
        print(f"    - {one_line(msg)}")
    return not rep.errors


INSTALL_HINTS = {
    "git": {"win": "winget install --id Git.Git -e", "mac": "brew install git", "linux": "sudo apt install git"},
    "npx": {"win": "winget install --id OpenJS.NodeJS.LTS -e", "mac": "brew install node",
            "linux": "sudo apt install nodejs npm"},
    "claude": {"win": "irm https://claude.ai/install.ps1 | iex", "mac": "curl -fsSL https://claude.ai/install.sh | bash",
               "linux": "curl -fsSL https://claude.ai/install.sh | bash"},
    "codex": {"win": "npm install -g @openai/codex", "mac": "npm install -g @openai/codex",
              "linux": "npm install -g @openai/codex"},
}


def platform_key() -> str:
    return "win" if IS_WINDOWS else ("mac" if sys.platform == "darwin" else "linux")


def install_tool(tool: str, default: bool) -> None:
    hint = INSTALL_HINTS[tool][platform_key()]
    if confirm(f"  Install {tool} now? ({hint})", default):
        shell = ["powershell", "-NoProfile", "-Command", hint] if IS_WINDOWS else ["bash", "-lc", hint]
        code = subprocess.run(shell).returncode
        result = "installed" if code == 0 else f"failed (code {code})"
        print(f"  {result} — if the command is not found, reopen the terminal and run setup again")


def ensure_tools(provider: str) -> None:
    """Git, Node and both CLIs. The active provider is mandatory; the other is offered as optional."""
    heading("Prerequisites")
    for tool in ("git", "npx", *PROVIDERS):
        if shutil.which(tool):
            print(f"  [ok]    {tool}")
        elif tool not in PROVIDERS or tool == provider:
            print(f"  [missing] {tool}")
            install_tool(tool, True)
        else:
            print(f"  [--]    {tool} not installed (optional: the other provider)")
            install_tool(tool, False)
    if shutil.which("claude") and claude_login() is False:
        print("  [--]    Claude Code not logged in: run `claude` once and authenticate")
    if shutil.which("codex") and not codex_login():
        print("  [--]    Codex not logged in: run `codex login` (ChatGPT account)")


def ensure_folders(cfg: dict) -> None:
    """Creates the folders AiDW needs; the project folders are only checked."""
    ctx = load_context(cfg, Report(quiet=True))
    created = tuple(path for path, _ in required_folders(cfg, ctx) if not path.is_dir())
    for path in created:
        path.mkdir(parents=True, exist_ok=True)
    check_folders(cfg, ctx, Report(), created)


def offer_mcp_registration(cfg: dict) -> None:
    rep = Report(quiet=True)
    ctx = load_context(cfg, rep)
    provider = cfg["provider"]["name"]
    required = ctx.get("required_mcp", []) if ctx else []
    if not required or not shutil.which(provider):
        return
    servers = list_mcp_servers(provider) or {}
    for name in required:
        if name in servers:
            continue
        hint = ctx.get("mcp", {}).get(name, {}).get("add" if provider == "claude" else "add_codex")
        if not hint:
            print(f"  [warn]  MCP {name!r} required by the context and without a registration command for {provider}")
            continue
        heading(f"MCP {name}")
        print(f"  Required by context {ctx['name']} and not registered in {provider}:\n    {hint}")
        if confirm("  Register now (user scope)?", True):
            shell = ["powershell", "-NoProfile", "-Command", hint] if IS_WINDOWS else ["bash", "-lc", hint]
            subprocess.run(shell)


def show(cfg: dict, catalog: dict) -> None:
    rep = Report()
    ctx = load_context(cfg, rep)
    resolved = resolve(cfg, catalog, ctx, available_skills(ctx, rep), rep)
    heading(f"AiDW · {PROVIDER_LABEL.get(cfg['provider']['name'], '?')} · delegation "
            f"{cfg['delegation']['mode']} · context {ctx['name'] if ctx else 'none'}")
    print(f"  {'NAME':<16} {'DISPLAY':<16} {'ROLE':<13} {'MODEL':<26} {'EFFORT':<8} KIND")
    for role, a in resolved.items():
        kind = "chat" if role == ORCHESTRATOR else (
            "subagent" if cfg["delegation"]["mode"] == "native" else "headless")
        status = "" if a["enabled"] else "  (disabled)"
        print(f"  {a['name']:<16} {a['display']:<16} {role:<13} {a['model']['model_id']:<26} "
              f"{a['effort'] or '—':<8} {kind}{status}")
    print(f"\n  Execution profile: {cfg['execution']['profile']} · providers: {', '.join(execution_providers(cfg))}")
    print(f"  State: {state_dir(ctx).as_posix()}")
    inherited = bool(ctx) and not (ctx.get("language") or "").strip()
    print(f"  Language: UI {language_label(ui_language(cfg))}; demand artifacts "
          f"{language_label(context_language(cfg, ctx))}" + (" (inherited from the UI)" if inherited else ""))


# ---------------------------------------------------------------------------
# aidw.py migrate [--apply]: the one-shot migration of the old names (MIGRATE_* tables). Dry run by default.
# ---------------------------------------------------------------------------

class Migration:
    """Collects (and, with `apply`, makes) the changes; each one is printed as `[kind] path: what`."""

    def __init__(self, apply: bool) -> None:
        self.apply = apply
        self.changes: list[tuple[str, str, str]] = []

    def note(self, kind: str, path: Path, what: str) -> None:
        self.changes.append((kind, rel(path), what))
        print(f"  [{kind}] {rel(path)}: {what}")

    def read(self, path: Path) -> str | None:
        """The text of a file to rewrite; a file that is not UTF-8 is left alone (rewriting it would lose bytes)."""
        try:
            return path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            self.note("skipped", path, "not UTF-8: left as it is")
            return None

    def write(self, path: Path, old: str, new: str, kind: str, what: str) -> None:
        if old == new:
            return
        self.note(kind, path, what)
        if self.apply:
            path.write_text(new, encoding="utf-8", newline="\n")

    def rename(self, src: Path, dst: Path, kind: str) -> bool:
        if dst.exists():
            self.note("conflict", src, f"{dst.name} already exists: kept both, merge them by hand")
            return False
        self.note(kind, src, f"{src.name} → {dst.name}")
        if self.apply:
            os.replace(src, dst)
        return True


def replace_quoted(text: str, names: dict[str, str], line_re: re.Pattern) -> tuple[str, list[str]]:
    """`"old"` → `"new"` on the lines that match `line_re`; returns the pairs changed."""
    pairs: list[str] = []

    def fix(line: str) -> str:
        if not line_re.match(line):
            return line
        for old, new in names.items():
            if f'"{old}"' in line:
                line = line.replace(f'"{old}"', f'"{new}"')
                pairs.append(f"{old} → {new}")
        return line
    return "".join(fix(x) for x in text.splitlines(keepends=True)), pairs


SKILL_LIST_RE = re.compile(r"(?ms)^[ \t]*(?:skills|preload)[ \t]*=[ \t]*\[.*?\]")


def replace_skill_names(text: str) -> tuple[str, list[str]]:
    """Old core skill names in the `skills`/`preload` arrays (one line or several) → the new ones."""
    pairs: list[str] = []

    def fix(match: re.Match) -> str:
        block = match.group(0)
        for old, new in MIGRATE_SKILLS.items():
            if f'"{old}"' in block:
                block = block.replace(f'"{old}"', f'"{new}"')
                pairs.append(f"{old} → {new}")
        return block
    return SKILL_LIST_RE.sub(fix, text), pairs


def migrate_config(m: Migration) -> None:
    """aidw.config.toml: the roles removed in flow v3 go, the planner and the explorer come with the default when the
    config lists its agents without them, and the old core skill names become the new ones. The comments stay."""
    if not CONFIG_FILE.exists():
        return
    text = CONFIG_FILE.read_text(encoding="utf-8")
    new = text
    for role in MIGRATE_REMOVED_ROLES:
        new, n = re.subn(rf"(?ms)^\[agents\.{re.escape(role)}\][^\n]*\n.*?(?=^\[|\Z)", "", new)
        if n:
            m.note("config", CONFIG_FILE, f"[agents.{role}] removed (role removed in flow v3)")
    new, pairs = replace_skill_names(new)
    for pair in dict.fromkeys(pairs):
        m.note("config", CONFIG_FILE, f"skill {pair}")
    if re.search(r"(?m)^\[agents\.", new):
        for role in MIGRATE_LATE_ROLES:
            if not re.search(rf"(?m)^\[agents\.{role}\]", new):
                block = [f"[agents.{role}]", *[f"{k} = {toml_value(v)}" for k, v in DEFAULT_AGENTS[role].items()
                                                if k != "tier"]]
                new = new.rstrip("\n") + "\n\n" + "\n".join(block) + "\n"
                m.note("config", CONFIG_FILE, f"[agents.{role}] added with the default (role added after this config)")
    if new != text and m.apply:
        backup = CONFIG_FILE.with_name(f"{CONFIG_FILE.name}.before-migrate.bak")
        number = 2
        while backup.exists():
            backup = CONFIG_FILE.with_name(f"{CONFIG_FILE.name}.before-migrate-{number}.bak")
            number += 1
        backup.write_text(text, encoding="utf-8", newline="\n")
        m.note("backup", backup, f"copy of {CONFIG_FILE.name} before removed roles")
        CONFIG_FILE.write_text(new, encoding="utf-8", newline="\n")


def migrate_context(m: Migration, d: Path) -> None:
    """contexts/<name>: old workflow names in [workflows.by_type] and in workflows/*.yaml, old core skill names."""
    toml = d / "context.toml"
    text = toml.read_text(encoding="utf-8")
    lines, section, pairs = text.splitlines(keepends=True), "", []
    for i, line in enumerate(lines):
        if line.lstrip().startswith("["):
            section = line.split("#")[0].strip()
            continue
        if (section == "[workflows]" and line.lstrip().startswith("by_type")) or section == "[workflows.by_type]":
            fixed, found = replace_quoted(line, MIGRATE_WORKFLOWS, re.compile(r"\s*[^#\s]"))
            lines[i] = fixed
            pairs += found
    new = "".join(lines)
    new, skill_pairs = replace_skill_names(new)
    for pair in dict.fromkeys(pairs):
        m.note("context", toml, f"workflow {pair}")
    for pair in dict.fromkeys(skill_pairs):
        m.note("context", toml, f"skill {pair}")
    if new != text and m.apply:
        toml.write_text(new, encoding="utf-8", newline="\n")
    for old, name in MIGRATE_WORKFLOWS.items():
        f = d / "workflows" / f"{old}.yaml"
        if not f.is_file():
            continue
        body = f.read_text(encoding="utf-8")
        fixed = re.sub(rf"(?m)^name:\s*{re.escape(old)}\s*$", f"name: {name}", body)
        m.write(f, body, fixed, "context", f"workflow name: {old} → {name}")
        m.rename(f, f.with_name(f"{name}.yaml"), "context")


def migrate_metrics(m: Migration, f: Path) -> None:
    """metrics.md from before flow v3: the Level column goes (header, separator and every row)."""
    text = m.read(f)
    if text is None or not METRICS_LEVEL_RE.search(text):
        return
    out, width = [], 0
    for line in text.splitlines(keepends=True):
        cells = line.rstrip("\r\n").strip().strip("|").split("|") if line.lstrip().startswith("|") else []
        if cells and not width and re.match(r"\s*(?:Date|Data)\s*$", cells[0], re.I):
            width = len(cells)
        if cells and width and len(cells) == width:
            line = "|" + "|".join(cells[:2] + cells[3:]) + "|" + line[len(line.rstrip("\r\n")):]
        out.append(line)
    m.write(f, text, "".join(out), "metrics", "Level column removed")


def migrate_references(m: Migration, folder: Path, renamed: dict[str, str]) -> None:
    """The demand's own artifacts name each other (a task file names `plano-<id>.md`): the exact old names of what
    was just renamed become the new ones, in every .md of the folder. Nothing else in the text changes."""
    if not renamed:
        return
    names = sorted(renamed, key=len, reverse=True)
    pattern = re.compile(r"(?<![\w-])(%s)(?![\w-])" % "|".join(re.escape(n) for n in names))
    for f in sorted(folder.glob("*.md")):  # in a dry run they still have the old names
        text = m.read(f)
        if text is None:
            continue
        new, count = pattern.subn(lambda x: renamed[x.group(1)], text)
        if count:
            m.write(f, text, new, "reference", f"{count} reference(s) to renamed files updated")


def migrate_demand(m: Migration, folder: Path) -> None:
    """A demand folder: old artifact, file and folder names; old steps in demand.json; the old Level column of
    metrics.md and SEM_ETAPA of the orchestrator metrics."""
    renamed: dict[str, str] = {}
    for old, new in MIGRATE_DIRS.items():
        if (folder / old).is_dir() and m.rename(folder / old, folder / new, "folder"):
            renamed[old] = new
    for old, new in MIGRATE_FILES.items():
        if (folder / old).is_file() and m.rename(folder / old, folder / new, "file"):
            renamed[old] = new
    for f in sorted(folder.glob("*.md")):
        for old, new in MIGRATE_ARTIFACTS:
            if f.name.startswith(old):
                if m.rename(f, folder / (new + f.name[len(old):]), "artifact"):
                    renamed[f.name] = new + f.name[len(old):]
                break
    migrate_references(m, folder, renamed)
    # read under the old name when only a dry run left it there
    metrics = next((x for x in (folder / "metrics.md", folder / "metricas.md") if x.is_file()), None)
    if metrics:
        migrate_metrics(m, metrics)
    orch = next((x for x in (folder / ORCH_METRICS, folder / "metricas-orquestrador.md") if x.is_file()), None)
    if orch and (text := m.read(orch)) is not None:
        m.write(orch, text, re.sub(r"(?m)^\|\s*SEM_ETAPA\s*\|", f"| {NO_STEP} |", text), "metrics",
                f"SEM_ETAPA → {NO_STEP}")
    f = folder / "demand.json"
    if not f.is_file():
        return
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        m.note("skipped", f, "unreadable JSON")
        return
    what = []
    if data.get("step") in MIGRATE_STEPS:
        what.append(f"step {data['step']} → {MIGRATE_STEPS[data['step']]}")
        data["step"] = MIGRATE_STEPS[data["step"]]
    for h in data.get("history") or []:
        if isinstance(h, dict) and h.get("step") in MIGRATE_STEPS:
            what.append(f"history step {h['step']} → {MIGRATE_STEPS[h['step']]}")
            h["step"] = MIGRATE_STEPS[h["step"]]
    if "mode" in data:
        what.append("session mode removed (dropped in flow v3)")
        data.pop("mode")
    for item in dict.fromkeys(what):
        m.note("demand", f, item)
    if what and m.apply:
        write_json_atomic(f, data)


def migrate_codex(m: Migration) -> None:
    """Old Codex installs put the `aidw` profile and the AiDW hooks into Codex; today's install is only agents and
    skills. The profile (an AiDW file) goes, and so do the AiDW groups in hooks.json (the user's own stay)."""
    if CODEX_PROFILE.is_file() and is_generated(CODEX_PROFILE.read_text(encoding="utf-8", errors="replace")):
        m.note("codex", CODEX_PROFILE, "old AiDW profile removed")
        if m.apply:
            CODEX_PROFILE.unlink()
    if not CODEX_HOOKS_FILE.is_file():
        return
    try:
        data = json.loads(CODEX_HOOKS_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        m.note("skipped", CODEX_HOOKS_FILE, "not valid JSON; remove the AiDW hooks by hand, if any")
        return
    if not any(is_aidw_hook_group(g) for gs in data.get("hooks", {}).values() for g in gs):
        return
    m.note("codex", CODEX_HOOKS_FILE, "old AiDW hooks removed")
    if not m.apply:
        return
    data = remove_codex_hooks(data)
    if data:
        CODEX_HOOKS_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    else:
        CODEX_HOOKS_FILE.unlink()


def migrate_all(m: Migration) -> None:
    """Collects all migration changes, optionally writing them through `m`."""
    migrate_config(m)
    states = [ROOT / "state"]
    for name in list_contexts():
        d = CONTEXTS_DIR / name
        migrate_context(m, d)
        try:
            raw = expand_vars(load_toml(d / "context.toml"), path_vars(d))
        except (OSError, tomllib.TOMLDecodeError) as e:
            m.note("skipped", d / "context.toml", f"unreadable TOML ({e})")
            continue
        states.append(ROOT / raw.get("state_dir", "state"))
    for sd in dict.fromkeys(p.resolve() for p in states):
        if sd.is_dir():
            for folder in sorted(x for x in sd.iterdir() if x.is_dir() and not x.name.startswith(".")):
                migrate_demand(m, folder)
    migrate_codex(m)


def migrate_command(apply: bool, as_json: bool = False) -> int:
    """Rewrites the old names in aidw.config.toml, in every context (context.toml, workflows/) and in every demand
    folder of their state dirs, and removes the Codex leftovers of old installs. Idempotent."""
    out = io.StringIO()
    preflight_output = ""
    blocked = False
    if apply:
        preflight = Migration(False)
        with contextlib.redirect_stdout(io.StringIO()) as scan:
            migrate_all(preflight)
        preflight_output = scan.getvalue()
        if any(kind == "conflict" for kind, _, _ in preflight.changes):
            m = preflight
            blocked = True
        else:
            m = Migration(True)
    else:
        m = Migration(False)
    with contextlib.redirect_stdout(out if as_json else sys.stdout):
        heading("Migration of old names" + ("" if apply else " (dry run: nothing is written; --apply writes)"))
        if blocked:
            print(preflight_output, end="")
        else:
            migrate_all(m)
        conflicts = sum(1 for c in m.changes if c[0] in ("conflict", "skipped"))
        done = len(m.changes) - conflicts
        if not m.changes:
            print("  nothing to migrate: every name is current")
        else:
            print(f"\n{done} change(s) {'made' if apply else 'to make'}"
                  + (f", {conflicts} to settle by hand" if conflicts else "")
                  + ("" if apply else " — run `python aidw.py migrate --apply` to write them"))
        if blocked:
            print("  migration blocked: settle the naming conflict(s) above before --apply; no files were changed")
    if as_json:
        print(json.dumps({"ok": not blocked, "apply": apply,
                          **({"error": "conflicts: settle them before --apply; no files were changed"} if blocked else {}),
                          "changes": [{"kind": k, "path": p, "what": w} for k, p, w in m.changes]},
                         ensure_ascii=False, indent=2))
    return 1 if blocked else 0


def main() -> int:
    for stream in (sys.stdout, sys.stderr):  # a cp1252 console breaks on accents and arrows
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="AiDW — orchestrator and specialized agents.")
    sub = parser.add_subparsers(dest="command")
    p_setup = sub.add_parser("setup", help="prerequisites + wizard (if needed) + apply + doctor")
    p_setup.add_argument("--reconfigure", action="store_true", help="redoes the wizard even with an existing config")
    p_setup.add_argument("--skip-tools", action="store_true", help="does not check/install prerequisites")
    p_conf = sub.add_parser("configure", help="interactive wizard")
    p_conf.add_argument("--defaults", action="store_true", help="writes the default config without asking")
    p_conf.add_argument("--provider", choices=PROVIDERS, help="with --defaults: provider of the default config")
    p_conf.add_argument("--language", help='with --defaults: [ui] language, a BCP-47 tag ("en", "pt-BR"; default en)')
    p_apply = sub.add_parser("apply", help="validates aidw.config.toml, the context and the prompts; writes only the "
                             "run-time state under .aidw/ (and removes the old project mode's files at the root)")
    p_apply.add_argument("--dry-run", action="store_true", help="only validates and shows what would change")
    p_inst = sub.add_parser("install", help="installs AiDW in Claude for every folder (aidw plugin, with the active "
                            "context)")
    p_inst.add_argument("--dry-run", action="store_true", help="shows what would change, without changing anything")
    p_inst.add_argument("--force", action="store_true", help="overwrites a generated file changed by hand")
    p_inst.add_argument("--mcp", action="store_true",
                        help="registers in user scope the catalog MCPs that are missing (they start in every session)")
    p_inst.add_argument("--skip-cli", action="store_true", help=argparse.SUPPRESS)  # tests: without the Claude CLI
    p_inst.add_argument("--provider", choices=("claude", "codex", "gemini", "all"),
                        help="where to install (default: Claude and any already-installed Codex/Gemini)")
    p_uninst = sub.add_parser("uninstall", help="removes from Claude/Codex/Gemini only what install added")
    p_uninst.add_argument("--dry-run", action="store_true", help="shows what would change, without changing anything")
    p_uninst.add_argument("--skip-cli", action="store_true", help=argparse.SUPPRESS)
    p_uninst.add_argument("--provider", choices=("claude", "codex", "gemini", "all"), default="all")
    p_open = sub.add_parser("open", help="opens Claude or Codex in the folder (or in the demand's worktree)")
    p_open.add_argument("--provider", choices=("claude", "codex"), default="claude")
    p_open.add_argument("--demand", help="demand id: opens in its worktree")
    p_open.add_argument("--path", help="folder (default: the current one)")
    p_open.add_argument("--print", action="store_true", help="only shows the command")
    p_open.add_argument("--no-orchestrate", action="store_true", help="with --demand: opens without calling the "
                        "orchestrator")
    p_open.add_argument("--app", action="store_true", help="with --provider codex: opens the Codex desktop app in the "
                        "folder (the worktree, or the demand folder when there are several) instead of the terminal")
    p_open.add_argument("--repo", help="with --demand of more than one repository: the worktree where the session "
                        "opens (repository path or name; default: the first one created)")
    p_status = sub.add_parser("status", help="quick view: install, active demands, worktrees and pending items")
    p_status.add_argument("--json", action="store_true")
    p_status.add_argument("--agents", action="store_true", help="the resolved agents instead: name, model, effort "
                          "and kind of each, the state folder and the languages")
    p_wt = sub.add_parser("worktree", help="worktree per demand: create, list, inspect, remove, cleanup")
    wt = p_wt.add_subparsers(dest="wt_action", required=True)
    w_create = wt.add_parser("create", help="creates (or returns) the demand's worktree in a repository")
    w_create.add_argument("--repo", required=True, help="repository folder (or a folder inside it)")
    w_create.add_argument("--demand", required=True, help="demand id, e.g. us-1234")
    w_create.add_argument("--slug", help="short summary for the branch name")
    w_create.add_argument("--base", help="worktree base (default: origin's default branch)")
    w_create.add_argument("--pr", help="review someone else's PR <n>: a read-only worktree on the PR merged into the "
                          "target, with no branch, and the diff in the demand folder; run again to update to the new "
                          "version")
    wt.add_parser("list", help="registered worktrees and the state of each one")
    for name, help_text in (("inspect", "details of a worktree"), ("remove", "removes a clean, integrated worktree")):
        w = wt.add_parser(name, help=help_text)
        w.add_argument("target", help="worktree path or demand id")
        w.add_argument("--repo", help="repository, when the demand has more than one")
    w_clean = wt.add_parser("cleanup", help="cleans orphan registry entries and, with --closed or --prune-build, "
                                            "closed worktrees or build outputs")
    w_clean.add_argument("--closed", action="store_true",
                         help="removes clean, published worktrees of closed demands (done or dropped)")
    w_clean.add_argument("--older-than", type=int, metavar="DAYS",
                         help="with --closed or --prune-build: only demands updated at least DAYS days ago")
    w_clean.add_argument("--prune-build", action="store_true",
                         help="removes untracked, gitignored bin/ and obj/ folders from registered worktrees")
    w_clean.add_argument("--dry-run", action="store_true",
                         help="shows what would be removed without changing disk or the registry")
    w_launch = wt.add_parser("t3-launch", help="T3 Code: the t3_thread_launch payload that opens the demand in its "
                             "own thread, on worktrees T3 creates (shown in its diff panel)")
    w_launch.add_argument("--demand", required=True, help="demand id, e.g. us-1234")
    w_launch.add_argument("--repo", action="append", help="main checkout of a repository the demand changes "
                          "(repeat for each)")
    w_launch.add_argument("--mode", choices=("go", "fix", "pr-review"), help="mode the new thread resumes "
                          "(default: go; pr-review with --pr)")
    w_launch.add_argument("--slug", help="short summary for the branch name")
    w_launch.add_argument("--base", help="base of every repository (default: origin's default branch)")
    w_launch.add_argument("--base-for", action="append", help="<repository folder>=<base>: another base for one "
                          "repository (adopt re-points it)")
    w_launch.add_argument("--pr", help="review someone else's PR <n>: branch review/pr-<n> from the target")
    w_launch.add_argument("--project-id", help="the context project's T3 id, when the shell has no ACP bridge")
    w_mig = wt.add_parser("t3-migrate", help="T3 Code: moves an in-progress demand (AiDW worktrees) to its own T3 "
                          "thread: backup, detach, launch payload; adopt restores the changes")
    w_mig.add_argument("--demand", required=True, help="demand id")
    w_mig.add_argument("--mode", choices=("go", "fix"), help="mode the new thread resumes (default: go)")
    w_mig.add_argument("--project-id", help="the context project's T3 id, when the shell has no ACP bridge")
    w_adopt = wt.add_parser("adopt", help="T3 Code: registers the worktrees T3 created for the demand's thread")
    w_adopt.add_argument("--demand", required=True, help="demand id")
    w_adopt.add_argument("--pr", help="brings PR <n> into the review worktree as pending changes")
    w_adopt.add_argument("--path", help="a folder inside the T3 task folder (default: the current one)")
    wt.add_parser("hook-create")  # the plugin's WorktreeCreate/WorktreeRemove hooks (internal use)
    wt.add_parser("hook-remove")
    for w in wt.choices.values():
        w.add_argument("--json", action="store_true", help="JSON output")
    p_t3 = sub.add_parser("t3", help="T3 Code: the active context's project")
    t3p = p_t3.add_subparsers(dest="t3_action", required=True)
    t3p.add_parser("project", help="ensures the context's T3 project (its repositories and demand folder as "
                   "trackedFolders) and drops stale demand worktrees from the current project").add_argument(
        "--json", action="store_true", help="JSON output")
    p_ctx = sub.add_parser("context", help="work contexts: list, check, use, create")
    cx = p_ctx.add_subparsers(dest="ctx_action", required=True)
    cx.add_parser("list", help="available contexts and which one is active")
    c_check = cx.add_parser("check", help="validates a context as if it were active (default: the active one), "
                            "fetching its upstreams")
    c_check.add_argument("name", nargs="?", default="", help="context name (default: the active one)")
    c_check.add_argument("--upstream", action="store_true", help="only the active context's upstreams: fetches them "
                         "and says whether the copies or the local checkout fell behind (silent when up to date)")
    c_check.add_argument("--no-fetch", action="store_true", help="compares the upstreams with the last fetched state")
    c_use = cx.add_parser("use", help="activates a context (apply and, if installed, install)")
    c_use.add_argument("name", nargs="?", default="", help="context name (empty = none)")
    c_use.add_argument("--skip-install", action="store_true", help="does not reinstall the plugin")
    c_use.add_argument("--skip-cli", action="store_true", help=argparse.SUPPRESS)
    c_create = cx.add_parser("create", help="creates contexts/<name>/ with the minimal structure and its own git")
    c_create.add_argument("name")
    c_create.add_argument("--description")
    c_create.add_argument("--mcp", help="required MCP servers (comma-separated)")
    c_create.add_argument("--env", help="required environment variables (comma-separated)")
    c_create.add_argument("--language", help="language of the context's content and demand artifacts (BCP-47 tag; "
                          "default: the AiDW [ui] language)")
    for c in cx.choices.values():
        c.add_argument("--json", action="store_true", help="JSON output")
    p_dm = sub.add_parser("demand", help="demand state for resuming: set, show, list")
    dm = p_dm.add_subparsers(dest="dm_action", required=True)
    d_set = dm.add_parser("set", help="creates or updates demand.json (step, status, title, note)")
    d_set.add_argument("id", help="demand id, e.g. us-1234")
    d_set.add_argument("--step", help="current step: UNDERSTAND or a NEXT ACTION action")
    d_set.add_argument("--status", choices=DEMAND_STATUS,
                       help="dropped: abandoned or a test, closed without /aidw:done (no knowledge, no commit)")
    d_set.add_argument("--title")
    d_set.add_argument("--note", help="where it stopped / next step")
    d_set.add_argument("--summary", help="what the demand is about, in up to 4 lines (the panel shows it in the "
                       "demand map)")
    d_set.add_argument("--pr", action="append", metavar="REPO=N",
                       help="open PR of one of the demand's repositories (repeatable): App=1234")
    d_set.add_argument("--task", action="append", metavar="TICKET=ID",
                       help="work item (Task) created for a ticket (repeatable): front=5001")
    d_set.add_argument("--loop", help="fix loop after delivery (e.g. bug-1234): the rounds of "
                                      "review-<id>-<loop>-r<N>.md count from 1; `-` clears it")
    d_set.add_argument("--extra-step", action="append", metavar="STEP",
                       help="outside step of the context that the demand goes through (repeatable; the panel shows "
                            "it): UX_VALIDATION; `-UX_VALIDATION` removes it")
    d_show = dm.add_parser("show", help="shows demand.json")
    d_show.add_argument("id")
    d_list = dm.add_parser("list", help="the context's demands (most recent first)")
    d_list.add_argument("--active", action="store_true",
                        help="only the unfinished ones (not done or dropped), grouped: your turn, waiting outside "
                             "AiDW, paused, idle")
    d_list.add_argument("--stale-days", type=int, default=STALE_DAYS,
                        help=f"days without a `demand set` after which an unfinished demand is idle (default {STALE_DAYS})")
    for d in dm.choices.values():
        d.add_argument("--json", action="store_true", help="JSON output")
    p_ss = sub.add_parser("session", help="binds this session to orchestrator mode and to the demand: bind, unbind")
    ss = p_ss.add_subparsers(dest="ss_action", required=True)
    s_bind = ss.add_parser("bind", help="registers the session in orchestrator mode (and the demand it drives)")
    s_bind.add_argument("--demand", help="demand id in the active context (the folder with demand.json)")
    s_bind.add_argument("--mode", help="the orchestrator mode the `/aidw` router chose (go, fix, survey, ask…): the "
                                       "session resumes with it after a compaction")
    s_bind.add_argument("--request", help="the user's request, as the router received it (a reminder after a "
                                          "compaction; up to 200 characters)")
    ss.add_parser("unbind", help="takes the session out of orchestrator mode")
    for s in ss.choices.values():
        s.add_argument("--session", help=f"session id (default: ${SESSION_ENV})")
        s.add_argument("--json", action="store_true", help="JSON output")
    p_kb = sub.add_parser("kb", help="the context's knowledge base: show, search, check, index, collect")
    kb = p_kb.add_subparsers(dest="kb_action", required=True)
    k_show = kb.add_parser("show", help="a note with its links and who cites it")
    k_show.add_argument("name", help="note name, system key, alias or title")
    k_show.add_argument("--brief", action="store_true", help="only the note, without the list of links and citers")
    k_search = kb.add_parser("search", help="notes with all the words (accent- and case-insensitive)")
    k_search.add_argument("term", nargs="+")
    k_search.add_argument("--limit", type=int, default=15)
    kb.add_parser("check", help="broken links, repeated names, frontmatter, orphans and secrets")
    kb.add_parser("index", help="regenerates index.md (notes by type and glossary)")
    k_collect = kb.add_parser("collect", help="gathers what the demand learned into collect-<id>.md (for /aidw:done)")
    k_collect.add_argument("demand", help="demand id (the folder in state_dir)")
    for k in kb.choices.values():
        k.add_argument("--json", action="store_true", help="JSON output")
    p_proj = sub.add_parser("project", help="the folder's project: repository, system, context and demand")
    proj = p_proj.add_subparsers(dest="proj_action", required=True)
    p_detect = proj.add_parser("detect", help="detects the project from a folder")
    p_detect.add_argument("--path", default=".", help="folder (default: the current one)")
    p_detect.add_argument("--json", action="store_true", help="JSON output")
    sub.add_parser("doctor", help="checks everything and says whether the environment is ready")
    p_host = sub.add_parser("host", help="detects the current host (t3-code, claude-code, codex, gemini) as JSON")
    p_host.add_argument("--json", action="store_true", help="JSON output (default)")
    p_grd = sub.add_parser("guard", help="read-only worktree guard for cross-provider agents: snapshot, check")
    grd = p_grd.add_subparsers(dest="guard_action", required=True)
    for g_name, g_help in (("snapshot", "records the worktree fingerprint before a read-only agent runs"),
                           ("check", "checks whether the worktree changed (returns state: agent_wrote if modified)")):
        gp = grd.add_parser(g_name, help=g_help)
        gp.add_argument("--worktree", required=True, help="worktree folder")
        gp.add_argument("--demand", required=True, help="demand folder or id")
        gp.add_argument("--label", default="default", help="optional snapshot label")
        gp.add_argument("--json", action="store_true", help="pretty JSON output")
    p_mod = sub.add_parser("models", help="shows the model family ruler, resolved newest models per provider and "
                           "warns about any new family not yet in the ruler")
    p_mod.add_argument("--capabilities", help="path to a capabilities JSON (e.g. T3 orchestrator_capabilities)")
    p_mod.add_argument("--json", action="store_true", help="JSON output")
    p_rt = sub.add_parser("route", help="resolves provider, model, effort and method before each delegation "
                          "(--session: overview table; --report: calibration report across demands)")
    p_rt.add_argument("--role", help="role or agent name (planner, explorer, coder, reviewer, qa, documenter)")
    p_rt.add_argument("--demand", help="demand folder or demand id (reads plan/survey/routes and saves routes.json)")
    p_rt.add_argument("--delivery", help="delivery id in the plan, e.g. E1")
    p_rt.add_argument("--round", type=int, default=1, help="round number (default 1; >1 uses fix-review / stickiness)")
    p_rt.add_argument("--kind", default="default",
                      help="delegation kind: default | fix | trivial | survey | deep | plan-fix | light")
    p_rt.add_argument("--signal", action="append", help="extra complexity signal (repeatable, e.g. auth, migration)")
    p_rt.add_argument("--raise-to", help="raise complexity by at most one level (requires --reason; never lowers)")
    p_rt.add_argument("--reason", help="named reason required when using --raise-to")
    p_rt.add_argument("--dev-provider", help="provider that ran the coder (enforces cross-provider review)")
    p_rt.add_argument("--host", help="override detected host (e.g. t3-code, claude-code, codex)")
    p_rt.add_argument("--chat-provider", help="override detected chat provider (claude | codex)")
    p_rt.add_argument("--capabilities", help="path to a capabilities JSON (e.g. T3 orchestrator_capabilities)")
    p_rt.add_argument("--no-save", action="store_true", help="do not write routes.json in the demand folder")
    p_rt.add_argument("--session", action="store_true", help="show the session routing table for all roles")
    p_rt.add_argument("--report", action="store_true", help="calibration report: level x provider x kept findings x cost")
    p_rt.add_argument("--json", action="store_true", help="JSON output")
    p_mig = sub.add_parser("migrate", help="one-shot migration of the old (Portuguese, pre-flow-v3) names in the "
                           "config, the contexts and the demand folders; dry run unless --apply")
    p_mig.add_argument("--apply", action="store_true", help="writes the changes (default: only shows them)")
    p_mig.add_argument("--json", action="store_true", help="JSON output")
    p_del = sub.add_parser("delegate", help="runs an agent via a provider CLI executor (claude, codex, gemini)")
    p_del.add_argument("--provider", choices=tuple(ADAPTERS), help="provider to execute on (default: routes.json or config)")
    p_del.add_argument("--agent", required=True, help="agent name or role")
    p_del.add_argument("--effort", choices=EFFORTS, help="effort of this task (default: routes.json or agent's)")
    p_del.add_argument("--model", help="model id or catalog key (default: routes.json or provider ruler)")
    p_del.add_argument("--task", required=True, help=".md file with the task")
    p_del.add_argument("--demand", required=True, help="demand folder (result and metrics.md)")
    p_del.add_argument("--worktree", help="worktree path (enables automatic read-only guard for read-only roles)")
    p_del.add_argument("--label", help="result label, e.g. t1-r1 (default: the task file name)")
    p_del.add_argument("--max-turns", type=int, help="turn limit (Claude)")
    p_del.add_argument("--timeout", type=int, default=3600, help="maximum time in seconds (default 3600)")
    p_rec = sub.add_parser("record", help="records a delegation made with a native subagent (--orchestrator: a "
                           "turn of the main chat)")
    p_rec.add_argument("--orchestrator", action="store_true", help="adds a main chat turn to the orchestrator metrics "
                       "file instead (written by the mod): --demand, --session, --model, --step and the tokens")
    p_rec.add_argument("--agent", help="name, role or variant (e.g. coder-high); required without --orchestrator")
    p_rec.add_argument("--effort", choices=EFFORTS, help="effort used (default: the variant's or the level's)")
    p_rec.add_argument("--label", help="label, e.g. t1-r1; required without --orchestrator")
    p_rec.add_argument("--demand", required=True, help="demand folder (metrics.md)")
    p_rec.add_argument("--state", help="state of the agent's final JSON")
    p_rec.add_argument("--tokens", type=int, help="Claude: subagent_tokens from the Agent result")
    p_rec.add_argument("--tool-uses", type=int, help="Claude: tool_uses from the Agent result")
    p_rec.add_argument("--duration-ms", type=int, help="Claude: duration_ms from the Agent result")
    p_rec.add_argument("--codex-task", help="Codex: task_name of the spawn (reads the real tokens from the session)")
    p_rec.add_argument("--usage-model", help="Claude (mod): model of the subagent's responses, for the cost in US$")
    for name in ("input", "cache-write", "cache-read", "output"):
        p_rec.add_argument(f"--{name}", type=int, default=0, help=f"Claude (mod): {name} tokens summed from the "
                                                                       "subagent")
    p_rec.add_argument("--session", help="with --orchestrator: chat session id")
    p_rec.add_argument("--model", help="model used (alias or model_id; with --orchestrator: API id that answered)")
    p_rec.add_argument("--provider", choices=EXECUTION_PROVIDERS, help="provider that ran the delegation (e.g. gemini)")
    p_rec.add_argument("--host", help="host where the delegation ran (e.g. t3, claude-code, codex)")
    p_rec.add_argument("--t3-task", help="T3 Code delegate_task id (recorded with --host t3)")
    p_rec.add_argument("--level", help="complexity level of this delegation (default: from routes.json)")
    p_rec.add_argument("--signals", help="comma-separated complexity signals (default: from routes.json)")
    p_rec.add_argument("--step", help="with --orchestrator: demand step in which the turn happened")
    args = parser.parse_args()
    command = args.command or "setup"
    if command == "record" and args.orchestrator:
        if not args.session:
            print(json.dumps({"ok": False, "error": "record --orchestrator needs --session"}))
            return 1
        return record_orchestrator(args)  # on every turn: without loading the catalog or the configuration
    if command == "migrate":
        return migrate_command(args.apply, args.json)
    if command == "host":
        return host_command(load_config(), args)
    if command == "record" and not (args.agent and args.label):
        print(json.dumps({"ok": False, "error": "record needs --agent and --label (or --orchestrator)"}))
        return 1

    catalog = load_catalog()
    cfg = load_config()

    if command == "configure":
        if args.defaults:
            cfg = default_config(args.provider or (cfg or default_config())["provider"]["name"])
            if args.language:
                if not LANGUAGE_TAG_RE.match(args.language.strip()):
                    print(f"[error] invalid language tag {args.language!r} (BCP-47, e.g. en, pt-BR)")
                    return 1
                cfg["ui"]["language"] = args.language.strip()
        else:
            cfg = wizard(cfg or default_config((installed_providers() or ["claude"])[0]), catalog)
        save_config(cfg)
        print("Next step: python aidw.py install (and `--provider codex` for Codex)")
        return 0

    if command == "setup":
        if cfg is None or getattr(args, "reconfigure", False):
            first = "claude" if shutil.which("claude") or not installed_providers() else installed_providers()[0]
            cfg = wizard(cfg or default_config(first), catalog)
            if not confirm("\nSave and apply this configuration?", True):
                print("Nothing was saved.")
                return 1
            save_config(cfg)
        elif context_missing(cfg):
            heading("Context not found")
            ask_context(cfg, "")
            save_config(cfg)
        if not args.skip_tools:
            ensure_tools(cfg["provider"]["name"])
        ensure_folders(cfg)
        if not apply(cfg, catalog, dry=False, next_hint=False):  # setup ends with its own next step
            return 1
        offer_mcp_registration(cfg)
        ok = doctor(cfg, catalog)
        if not ok:
            print("\nFix the errors above and run setup again.")
        elif cfg["provider"]["name"] == "claude":
            print("\nNext step: `python aidw.py install`, then open a new Claude Code chat and call `/aidw`.")
        else:
            print("\nNext step: `python aidw.py install --provider codex`, then open Codex and call `$aidw`.")
        return 0 if ok else 1

    if cfg is None:
        print("aidw.config.toml not found. Run `python aidw.py setup` or `configure`.")
        return 1
    if command == "apply":
        return 0 if apply(cfg, catalog, dry=args.dry_run) else 1
    if command == "worktree":
        return worktree_command(cfg, args)
    if command == "t3":
        return t3_command(cfg, args)
    if command == "demand":
        return demand_command(cfg, args)
    if command == "session":
        return session_command(cfg, args)
    if command == "context":
        return context_command(cfg, catalog, args)
    if command == "kb":
        return kb_command(cfg, args)
    if command == "project":
        result = project_detect(cfg, args.path)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            for k, v in result.items():
                print(f"  {k:<15} {v}")
        return 0
    if command == "install":
        manifest_now = load_manifest()
        targets = (args.provider,) if args.provider else tuple(
            p for p in ("claude", "codex", "gemini") if p == "claude" or manifest_now.get(p)
        )
        if "all" in targets:
            targets = ("claude", "codex", "gemini")
        heading("Run-time state (.aidw)" + (" (dry-run)" if args.dry_run else ""))
        ok = sync_runtime(cfg, catalog, args.dry_run, Report())  # runtime.json for the guard and the mods
        if "claude" in targets:
            ok = install(cfg, catalog, args.dry_run, args.force, args.skip_cli, args.mcp) and ok
        if "codex" in targets:
            ok = install_codex(cfg, catalog, args.dry_run, args.force) and ok
        if "gemini" in targets:
            ok = install_gemini(cfg, catalog, args.dry_run, args.force) and ok
        return 0 if ok else 1
    if command == "uninstall":
        ok = True
        if args.provider in ("gemini", "all"):
            ok = uninstall_gemini(args.dry_run) and ok
        if args.provider in ("codex", "all"):
            ok = uninstall_codex(args.dry_run) and ok
        if args.provider in ("claude", "all"):
            ok = uninstall(args.dry_run, args.skip_cli) and ok
        return 0 if ok else 1
    if command == "open":
        if args.app and args.provider != "codex":
            print("[error] --app is Codex's (`--provider codex --app`); in Claude, the desktop app opens the folder "
                  "through the picker")
            return 1
        return open_command(cfg, args.provider, args.demand or "", args.path or "", args.print,
                            not args.no_orchestrate, args.repo or "", args.app)
    if command == "status":
        if args.agents:
            show(cfg, catalog)
            return 0
        return status_command(cfg, catalog, args.json)
    if command == "doctor":
        return 0 if doctor(cfg, catalog) else 1
    if command == "guard":
        return guard_command(cfg, args)
    if command == "models":
        return models_command(cfg, catalog, args)
    if command == "route":
        return route_command(cfg, catalog, args)
    if command == "delegate":
        return delegate(cfg, catalog, args)
    if command == "record":
        return record(cfg, catalog, args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
