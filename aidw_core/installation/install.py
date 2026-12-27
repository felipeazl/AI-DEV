"""Compatibility exports for provider installation helpers."""

from aidw_core.installation.install_claude import (
    check_global_install, claude_cli, global_managed_settings, install, installed_plugins,
    known_marketplaces, mcp_add_args, merge_owned, merge_user_settings, uninstall, user_mcp_servers,
)
from aidw_core.installation.install_codex import (
    build_codex_install, check_codex_install, codex_multi_agent_enabled, codex_skill_copy, install_codex,
    is_aidw_hook_group, remove_codex_hooks, remove_empty_codex_dirs, uninstall_codex,
)
from aidw_core.installation.install_gemini import (
    build_gemini_install, check_gemini_install, antigravity_mcp_servers, install_gemini,
    remove_empty_gemini_dirs, render_antigravity_subagent, uninstall_gemini,
)
from aidw_core.installation.install_manifest import load_manifest
