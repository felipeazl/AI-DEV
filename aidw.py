"""AiDW command-line entry point and backwards-compatible Python exports."""
import sys

if sys.version_info < (3, 11):
    sys.exit("AiDW requires Python 3.11+ (uses tomllib).")

from aidw_core.cli.bootstrap import main

if __name__ == "__main__":
    sys.exit(main())
else:
    import shutil
    import subprocess
    import aidw_core.installation.install as install_module
    from aidw_core.cli.dispatch import build_parser
    from aidw_core.config.settings import (
        ADVANCED_SECTIONS, AGENT_ADVANCED_KEYS, DEFAULT_LANGUAGE, LANGUAGE_NAMES, LANGUAGE_TAG_RE,
        RULE_LINE_RE, SYSTEMS_BY_ROLE, USER_KEYS, advanced_config_lines, agent_config_lines,
        agent_differences, agent_names, attach_variants, available_skills, check_environments,
        check_execution, check_privacy_config, code_dirs, codex_available_models, codex_cached_models,
        config_hints, context_external_steps, context_files, context_language, context_missing,
        context_routing_file, csv_field, deep_merge, default_config, discover_provider_models,
        environment_lines, equivalent_model, execution_providers, expand_vars, language_label, list_contexts,
        load_catalog, load_config, load_config_state, load_context, load_mcp_catalog, load_provider_ruler,
        load_raw_config, load_routing, load_toml, orchestrator_policy_refs, path_vars, plugin_name,
        policy_files, policy_roles, project_dirs, read_frontmatter, render_config, required_folders, resolve,
        resolve_provider_models, routing_matrix, routing_rules_table, rule_comments, save_config,
        save_config_state, session_dirs, set_active_context, slugify, state_active_context, state_dir,
        systems_mode, tier_model, toml_value, ui_language, worktree_root,
    )
    from aidw_core.config.context import (
        context_check, context_code_check, context_command, context_list, context_status, create_context,
        privacy_check, remote_host, upstream_check, upstream_command, upstream_ref,
    )
    from aidw_core.workspace.demands import (
        STALE_DAYS, demand_command, demand_list, demand_path, demand_set, exclude_root_claude_md,
        guard_module, load_demand, print_demand_groups, session_command, session_follow, short,
        update_demand_file,
    )
    from aidw_core.installation.doctor import (
        INSTALL_HINTS, check_folders, check_mcp, check_provider, claude_login, codex_login, doctor,
        ensure_folders, ensure_tools, env_defined, inside_git_repo, install_tool, list_mcp_servers,
        offer_mcp_registration, one_line, pending_apply, platform_key, show, version_tuple,
    )
    from aidw_core.infra.filesystem import is_link, make_link, norm_path, path_inside, remove_link, write_json_atomic
    from aidw_core.workspace.git import (
        common_git_ref, default_base, fetch_pr, fresh_base, git_out, git_proc, pr_ref, repo_info,
        write_pr_diff,
    )
    from aidw_core.cli.guard_commands import guard_check, guard_command, guard_snapshot, worktree_fingerprint
    from aidw_core.installation.install import (
        build_codex_install, build_gemini_install, check_codex_install, check_gemini_install,
        check_global_install, claude_cli, codex_multi_agent_enabled, codex_skill_copy, antigravity_mcp_servers,
        global_managed_settings, install, install_codex, install_gemini, installed_plugins,
        is_aidw_hook_group, known_marketplaces, load_manifest, mcp_add_args, merge_owned, merge_user_settings,
        remove_codex_hooks, remove_empty_codex_dirs, remove_empty_gemini_dirs, render_antigravity_subagent,
        uninstall, uninstall_codex, uninstall_gemini, user_mcp_servers,
    )
    from aidw_core.knowledge.commands import (
        ANSWERED_FILE_RE, ANSWERED_GROUP_RE, CHECKLIST_CANDIDATE_RE, DECISIONS_RE, EFFORT_DEV_START,
        EFFORT_NOT_DEV, EFFORT_OUTSIDE, EFFORT_PR, KB_SECTION_RE, SURVEY_LABEL_RE, answered_questions,
        demand_effort, effort_lines, kb_check, kb_collect, kb_command, kb_outside, obsidian_config,
    )
    from aidw_core.knowledge.notes import (
        KB_COLORS, KB_CPF_RE, KB_MAX_LINES, KB_NEEDS_KEYWORDS, KB_NEEDS_SOURCE, KB_SECRET_RE, KB_SPECIAL,
        KB_STALE_DAYS, KB_TITLES, KB_TYPES, WIKILINK_RE, kb_brief, kb_dir, kb_find, kb_index, kb_index_text,
        kb_list, kb_load, kb_search,
    )
    from aidw_core.knowledge.markdown import cell, kb_frontmatter, kb_key, kb_norm, md_section, md_table, seconds
    from aidw_core.execution.metrics import (
        API_PRICES, NO_STEP, ORCH_COLS, ORCH_METRICS, STEP_COLS, api_cost, append_metrics, claude_limits,
        codex_limits, codex_subagent_usage, fmt_window, record, record_orchestrator, recorded_by_mod,
    )
    from aidw_core.installation.migration import (
        Migration, SKILL_LIST_RE, migrate_all, migrate_codex, migrate_command, migrate_config,
        migrate_context, migrate_demand, migrate_metrics, migrate_references, replace_quoted,
        replace_skill_names,
    )
    from aidw_core.routing.models import (
        EFFORTS, FOREIGN_GEMINI_PREFIXES, MODEL_VENDOR_PREFIXES, MODEL_VERSION_TOKEN_RE, load_capabilities,
        parse_model_family,
    )
    from aidw_core.config.paths import (
        AGENTS_DIR,
        AGENTS_MD,
        CLAUDE_AGENTS_JSON,
        CLAUDE_HOME,
        CLAUDE_MD,
        CLAUDE_SETTINGS,
        CLAUDE_SKILLS,
        CLAUDE_SUBAGENTS,
        CODEX_AGENTS_HOME,
        CODEX_CONFIG,
        CODEX_GLOBAL_RULES,
        CODEX_HOME,
        CODEX_HOOKS_FILE,
        CODEX_PROFILE,
        CODEX_RULES,
        CODEX_SKILLS,
        CODEX_SKILLS_HOME,
        CODEX_SUBAGENTS,
        CONFIG_FILE,
        CONFIG_STATE_FILE,
        CONTEXTS_DIR,
        DEFAULT_WORKTREE_ROOT,
        GEMINI_EXT_DIR,
        GEMINI_HOME,
        GEN_AGENTS_DIR,
        GEN_DIR,
        GUARD_SCRIPT,
        INSTALL_MANIFEST,
        IS_WINDOWS,
        KB_README_TEMPLATE,
        MARKETPLACE_DIR,
        MCP_CATALOG_FILE,
        MCP_JSON,
        MIGRATIONS_DIR,
        MODELS_FILE,
        MODE_SOURCES,
        ORCHESTRATOR_MD,
        ORCH_DIR,
        ORCH_REF_DIR,
        POLICIES_DIR,
        REGISTRY_FILE,
        ROOT,
        ROOT_CLAUDE_MD_EXCLUDE,
        ROUTING_FILE,
        RUNTIME_FILE,
        SKILLS_DIR,
        SURVEY_MD,
        T3_PROJECTS_FILE,
        USER_SETTINGS,
        WORKFLOWS_DIR,
    )
    from aidw_core.config.defaults import (
        ACTIONS,
        ADMIN_GUARD,
        ARTIFACT_PREFIXES,
        BUILD_PRUNE_DIRS,
        CLOSED_STATUS,
        CODEX_MULTI_AGENT_HINT,
        CODEX_NO_IMPLICIT,
        CODEX_NS,
        CODEX_SUBAGENT_GUARD,
        COMPLEXITY_LEVELS,
        COMPLEXITY_ORDER,
        DEFAULT_AGENTS,
        DEFAULT_DENY,
        DEFAULT_EXECUTION_PROFILE,
        DEFAULT_MCP,
        DEFAULT_NAMES,
        DEFAULT_WORKTREE_LINKS,
        DELEGATED_ROLES,
        DELEGATION_MODES,
        DEMAND_GROUPS,
        DEMAND_RE,
        DEMAND_STATUS,
        EXECUTION_PROFILES,
        EXECUTION_PROVIDERS,
        EXPLORER,
        EXTERNAL_BEFORE,
        EXTERNAL_STEPS,
        EXTERNAL_STEP_RE,
        GENERATED_MARK,
        GENERATED_MARKS,
        GENERATED_MODES,
        GUARD_SNAPSHOT_FILE,
        ID_PATTERN,
        LEVEL_ALIASES,
        MARKETPLACE_NAME,
        METRICS_LEVEL_RE,
        MIGRATE_ARTIFACTS,
        MIGRATE_DIRS,
        MIGRATE_FILES,
        MIGRATE_LATE_ROLES,
        MIGRATE_REMOVED_ROLES,
        MIGRATE_SKILLS,
        MIGRATE_STEPS,
        MIGRATE_WORKFLOWS,
        ORCHESTRATOR,
        PLACEHOLDER_RE,
        PLANNER,
        PLUGIN_GUARD,
        PLUGIN_VERSION_BASE,
        PROVIDERS,
        PROVIDER_LABEL,
        READ_ONLY_ROLES,
        RESERVED_NAMES,
        ROUTER_RULES,
        ROUTES_FILE_NAME,
        RUN_PROFILE,
        SESSION_ENV,
        SLUG_RE,
        T3_CAPS_FILE_NAME,
        T3_LAUNCH_TOOL,
        T3_PROJECT_TOOLS,
        T3_REVIEW_PREFIX,
        TIERS,
        TOOL_MODES,
        artifact_kind,
        is_generated,
    )
    from aidw_core.infra.process import run
    from aidw_core.infra.prompts import ask, choose, confirm, normalize_dir, split_answer
    from aidw_core.execution.providers import (
        ADAPTERS, build_claude_cmd, build_codex_cmd, build_gemini_cmd, codex_git_env, codex_role_overrides,
        debug_dump, delegate, final_json, parse_claude_output, parse_codex_output, parse_gemini_output,
        run_claude, run_codex, run_gemini,
    )
    from aidw_core.workspace.registry import load_registry, save_registry
    from aidw_core.installation.render import (
        build_context_rules, GEN_REF_DIR, Templater, agent_tool_policy, aidw_command, aidw_skill, apply, build, build_plugin,
        check_external_steps, check_votes, check_workflows, claude_agent_entry, host_commands,
        codex_mcp_table, cross_provider_delegation_section, delegation_section, diff_mode, effort_table,
        entry_commands, expand_git_ask, explore_line, final_message_reminder, guard_skill,
        headless_delegation_section, is_admin_skill, language_lines, list_skill, mcp_agent_section,
        mcp_for_role, mcp_orchestrator_section, merge_list, mode_file, mode_rows, mode_source,
        orchestrator_reference_section, orchestrator_references, previous_runtime, record_hint,
        reference_section, remove_generated, remove_mcp_json_entries, remove_project_mode, render_agent,
        render_claude_subagent, render_codex_role, render_mode, render_orchestrator_common, resolve_mcp,
        runtime_lines, sha, shipped_skills, skill_modes, skills_section, suggest_mode, sync_claude_settings,
        sync_generated_dir, sync_runtime, sync_skill_links, systems_section, t3_demand_steps, team_section,
        variant_cells, workflow_files, workflows_section, write_if_changed, write_runtime,
    )
    from aidw_core.infra.report import Report, header, heading, model_label, model_tag, rel, variant_name, win
    from aidw_core.routing.state import (
        current_plan_file, load_demand_routes, parse_demand_complexity, resolve_demand_dir, save_demand_route,
    )
    from aidw_core.routing.complexity import (
        COMPLEXITY_LINE_RE, DEFAULT_ROUTING_MATRIX, DELIVERY_HEAD_RE, EFFORT_ORDER, FILES_LINE_RE,
        HIGH_RISK_SIGNALS, LEGACY_COMPLEX_RE, SIGNAL_ALIASES, SURVEY_SP_RE, T3_PROVIDER_MAP, TIER_ORDER,
        clamp_effort, classify_complexity, detect_host, enforce_floor, extract_signal_tokens,
        parse_plan_deliveries,
    )
    from aidw_core.routing.commands import (
        ensure_t3_capabilities, host_command, host_info, models_command, route_command, route_report_data,
        t3_capabilities_file,
    )
    from aidw_core.routing.policy import compute_route
    from aidw_core.installation.setup import (
        EXECUTION_PROFILE_HELP, ask_agent_names, ask_context, ask_execution, ask_language, ask_new_context,
        ask_project_dirs, installed_providers, wizard,
    )
    from aidw_core.cli.status import demand_worktrees, open_command, status_command, status_data
    from aidw_core.workspace.t3 import (
        t3_command, t3_context_folders, t3_context_project, t3_find_project, t3_folder, t3_here, t3_mcp_call,
        t3_merge_folders, t3_project_action, t3_prune_current_project, t3_repo_worktrees, t3_save_project,
        t3_saved_projects, t3_task_root, t3_thread_link, t3_userdata, t3_worktrees_dir,
    )
    from aidw_core.workspace.worktrees import (
        _entry_is_link, changed_files, demand_age_days, dir_size_bytes, find_worktree, format_bytes,
        in_demand_folder, link_outside, make_dep_links, migration_backup, migration_failed, migration_restore,
        plan_branch_base, pr_refresh, pr_squash, project_detect, prune_build_artifacts, prune_empty_dirs,
        review_clean, rmtree_no_links, system_for, t3_launch_payload, t3_take_back_branch, worktree_adopt,
        worktree_cleanup, worktree_command, worktree_create, worktree_hook_create, worktree_remove,
        worktree_state, worktree_t3_launch, worktree_t3_migrate, wt_folder,
    )
