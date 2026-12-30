"""Compatibility exports for provider installation helpers."""

from aidw_core.installation.install_claude import (
    check_global_install, claude_cli, global_managed_settings, install, installed_plugins,
    known_marketplaces, mcp_add_args, merge_owned, merge_user_settings, uninstall, user_mcp_servers,
)
from aidw_core.installation.install_manifest import load_manifest
