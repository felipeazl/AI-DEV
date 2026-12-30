"""Command-line argument definitions for AiDW."""

import argparse
from contextlib import redirect_stdout
from io import StringIO


def build_parser(*, providers, execution_providers, demand_status, stale_days, session_env, adapters, efforts):
    parser = argparse.ArgumentParser(description="AiDW — orchestrator and specialized agents.")
    sub = parser.add_subparsers(dest="command")
    p_setup = sub.add_parser("setup", help="prerequisites + wizard (if needed) + apply + doctor")
    p_setup.add_argument("--reconfigure", action="store_true", help="redoes the wizard even with an existing config")
    p_setup.add_argument("--skip-tools", action="store_true", help="does not check/install prerequisites")
    p_conf = sub.add_parser("configure", help="interactive wizard")
    p_conf.add_argument("--defaults", action="store_true", help="writes the default config without asking")
    p_conf.add_argument("--provider", choices=providers, help="with --defaults: provider of the default config")
    p_conf.add_argument("--language", help='with --defaults: [ui] language, a BCP-47 tag ("en", "pt-BR"; default en)')
    p_apply = sub.add_parser("apply", help="validates aidw.config.toml, the context and the prompts; writes only the "
                             "run-time state under .aidw/ (and removes the old project mode's files at the root)")
    p_apply.add_argument("--dry-run", action="store_true", help="only validates and shows what would change")
    p_inst = sub.add_parser("install", help="install AiDW profiles with the active context")
    p_inst.add_argument("--dry-run", action="store_true", help="shows what would change, without changing anything")
    p_inst.add_argument("--workers", choices=("native", "deepseek"), help="native agents or OpenCode Go CLI for the selected native profiles")
    p_inst.add_argument("--force", action="store_true", help="overwrites modified or untracked destinations and takes ownership for uninstall")
    p_inst.add_argument("--mcp", action="store_true",
                        help="registers in user scope the catalog MCPs that are missing (they start in every session)")
    p_inst.add_argument("--skip-cli", action="store_true", help=argparse.SUPPRESS)  # tests: without the Claude CLI
    inst_target = p_inst.add_mutually_exclusive_group()
    inst_target.add_argument("--provider", choices=("claude", "codex", "gemini", "antigravity", "all"),
                             help="legacy native target (cannot be combined with --profile)")
    inst_target.add_argument("--profile", action="append", choices=PROFILE_NAMES,
                             help="profile to install (repeatable; antigravity uses the Gemini installer)")
    p_uninst = sub.add_parser("uninstall", help="remove selected AiDW profiles")
    p_uninst.add_argument("--dry-run", action="store_true", help="shows what would change, without changing anything")
    p_uninst.add_argument("--skip-cli", action="store_true", help=argparse.SUPPRESS)
    uninst_target = p_uninst.add_mutually_exclusive_group()
    uninst_target.add_argument("--provider", choices=("claude", "codex", "gemini", "antigravity", "all"),
                               help="legacy native target (cannot be combined with --profile)")
    uninst_target.add_argument("--profile", action="append", choices=PROFILE_NAMES,
                               help="profile to remove (repeatable; antigravity uses the Gemini installer)")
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
    d_set.add_argument("--status", choices=demand_status,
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
    d_set.add_argument("--dead-end", action="append", metavar="TEXT",
                       help="what was tried and did not work (repeatable; the 20 most recent are kept): use up to "
                            "300 characters")
    d_set.add_argument("--open-question", action="append", metavar="TEXT",
                       help="a question still open (repeatable; the 20 most recent are kept): use up to 300 "
                            "characters")
    d_set.add_argument("--answered", action="append", metavar="TEXT",
                       help="closes the open question with this text, or the only one starting with it (repeatable)")
    d_show = dm.add_parser("show", help="shows demand.json")
    d_show.add_argument("id")
    d_list = dm.add_parser("list", help="the context's demands (most recent first)")
    d_list.add_argument("--active", action="store_true",
                        help="only the unfinished ones (not done or dropped), grouped: your turn, waiting outside "
                             "AiDW, paused, idle")
    d_list.add_argument("--all-contexts", action="store_true", help="the demands of every context and the ones without")
    d_list.add_argument("--stale-days", type=int, default=stale_days,
                        help=f"days without a `demand set` after which an unfinished demand is idle (default {stale_days})")
    for d in dm.choices.values():
        d.add_argument("--json", action="store_true", help="JSON output")
    p_vf = sub.add_parser("verify", help="runs build, test and verify of the demand's worktrees and records the "
                          "result for the current content (a commit needs it)")
    p_vf.add_argument("demand", help="demand id, e.g. us-1234")
    p_vf.add_argument("--timeout", type=int, default=1800, help="maximum seconds per command (default 1800)")
    p_vf.add_argument("--json", action="store_true", help="JSON output")
    p_ss = sub.add_parser("session", help="binds this session to orchestrator mode and to the demand: bind, unbind")
    ss = p_ss.add_subparsers(dest="ss_action", required=True)
    s_bind = ss.add_parser("bind", help="registers the session in orchestrator mode (and the demand it drives)")
    s_bind.add_argument("--demand", help="demand id in the active context (the folder with demand.json)")
    s_bind.add_argument("--mode", help="the orchestrator mode the `/aidw` router chose (go, fix, survey, ask…): the "
                                       "session resumes with it after a compaction")
    s_bind.add_argument("--request", help="the user's request, as the router received it (a reminder after a "
                                          "compaction; up to 200 characters)")
    ss.add_parser("unbind", help="takes the session out of orchestrator mode")
    s_rules = ss.add_parser("rules", help="the context of this session: its name, its own modes and, with --role, "
                                          "the rules of an agent")
    s_rules.add_argument("--role", help="agent role (coder, reviewer…): prints the file with its context rules")
    s_rules.add_argument("--request", help="the user's request: a demand it names chooses the context")
    for s in ss.choices.values():
        s.add_argument("--session", help=f"session id (default: ${session_env})")
        s.add_argument("--json", action="store_true", help="JSON output")
    p_kb = sub.add_parser("kb", help="the context's knowledge base: show, search, check, index, collect, stamp, stale, "
                            "affected")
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
    k_stamp = kb.add_parser("stamp", help="records a note's codigo references against the repository's main branch")
    k_stamp.add_argument("name", help="note name, system key, alias or title")
    k_stamp.add_argument("refs", nargs="+", metavar="REPO:PATH",
                         help="code reference: repository folder and path inside it, e.g. Payments:src/A.cs")
    kb.add_parser("stale", help="notes with codigo whose code changed, is missing or is not merged on the main branch")
    k_affected = kb.add_parser("affected", help="notes that cite files changed by a demand")
    k_affected.add_argument("--demand", required=True, metavar="ID", help="demand id (reads repos of demand.json)")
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
    p_rt.add_argument("--workers", choices=("native", "deepseek"), help="override the installed worker mode for this route")
    p_rt.add_argument("--role", help="role or agent name (planner, explorer, coder, reviewer, qa, documenter)")
    p_rt.add_argument("--qa-task", choices=("plan", "manual", "data", "automated"), default="plan", help="QA purpose (default: plan)")
    p_rt.add_argument("--demand", help="demand folder or demand id (reads plan/survey/routes and saves routes.json)")
    p_rt.add_argument("--delivery", help="delivery id in the plan, e.g. E1")
    p_rt.add_argument("--round", type=int, default=1, help="round number (default 1; >1 uses fix-review / stickiness)")
    p_rt.add_argument("--kind", default="default",
                      help="delegation kind: default | fix | trivial | survey | deep | plan-fix | light")
    p_rt.add_argument("--signal", action="append", help="extra complexity signal (repeatable, e.g. auth, migration)")
    p_rt.add_argument("--raise-to", help="raise complexity by at most one level (requires --reason; never lowers)")
    p_rt.add_argument("--reason", help="named reason required when using --raise-to")
    p_rt.add_argument("--dev-provider", help="provider that ran the coder (recorded as context)")
    p_rt.add_argument("--host", help="override detected host (e.g. t3-code, antigravity, claude-code, codex)")
    p_rt.add_argument("--chat-provider", help="override detected chat provider (claude | codex)")
    p_rt.add_argument("--capabilities", help="path to a capabilities JSON (e.g. T3 orchestrator_capabilities)")
    p_rt.add_argument("--no-save", action="store_true", help="do not write routes.json in the demand folder")
    p_rt.add_argument("--without", action="append", choices=("opencode", "codex", "antigravity"),
                      metavar="PROVIDER", help="ignore this provider in this decision (repeatable)")
    p_rt.add_argument("--second-opinion", action="store_true",
                      help="route the reviewer's second opinion on Codex instead of the reviewer route")
    p_rt.add_argument("--session", action="store_true", help="show the session routing table for all roles")
    p_rt.add_argument("--report", action="store_true", help="calibration report: level x provider x kept findings x cost")
    p_rt.add_argument("--json", action="store_true", help="JSON output")
    p_mig = sub.add_parser("migrate", help="one-shot migration of the old (Portuguese, pre-flow-v3) names in the "
                           "config, the contexts and the demand folders; dry run unless --apply")
    p_mig.add_argument("--apply", action="store_true", help="writes the changes (default: only shows them)")
    p_mig.add_argument("--json", action="store_true", help="JSON output")
    p_del = sub.add_parser("delegate", help="runs an agent via a provider CLI executor (claude, codex, gemini, opencode)")
    p_del.add_argument("--provider", choices=tuple(dict.fromkeys((*adapters, "antigravity"))),
                       help="provider to execute on (default: routes.json or config)")
    p_del.add_argument("--agent", required=True, help="agent name or role")
    p_del.add_argument("--effort", choices=efforts, help="effort of this task (default: routes.json or agent's)")
    p_del.add_argument("--model", help="model id or catalog key (default: routes.json or provider ruler)")
    p_del.add_argument("--task", required=True, help=".md file with the task")
    p_del.add_argument("--demand", required=True, help="demand folder (result and metrics.md)")
    p_del.add_argument("--delivery", help="plan delivery, e.g. E1: runs that delivery's latest route (needed when "
                       "deliveries of the same role run in parallel)")
    p_del.add_argument("--worktree", help="worktree path (enables automatic read-only guard for read-only roles)")
    p_del.add_argument("--label", help="result label, e.g. t1-r1 (default: the task file name)")
    p_del.add_argument("--second-opinion", action="store_true",
                       help="use the reviewer:second-opinion route and suffix the default label with the provider")
    p_del.add_argument("--max-turns", type=int, help="turn limit (Claude)")
    p_del.add_argument("--timeout", type=int, default=3600, help="maximum time in seconds (default 3600)")
    p_wk = sub.add_parser("workers", help="who does the delegated work: your native agents, or DeepSeek through the "
                          "OpenCode Go CLI (the chat plans and reviews). Without a mode, shows the current one")
    p_wk.add_argument("mode", nargs="?", choices=("native", "deepseek"))
    p_wk.add_argument("--profile", action="append", choices=("claude", "codex", "antigravity"),
                      help="host to change, repeatable (default: claude)")
    p_wk.add_argument("--usage", action="store_true",
                      help="JSON with the OpenCode Go plan quota (asked with the login saved in OpenCode) and this machine's use "
                      "({} while Claude uses its native agents)")
    p_prov = sub.add_parser("providers", help="turns CLI providers on or off in Claude Code; without an action, lists them")
    p_prov.add_argument("action", nargs="?", choices=("on", "off", "assign", "model"),
                        help="on, off, assign a function to a provider, or choose a function's model family")
    p_prov.add_argument("name", nargs="?", help="provider for on/off; function for assign/model")
    p_prov.add_argument("provider", nargs="?", help="provider for assign; family or auto for model")
    p_prov.add_argument("--provider", dest="target_provider",
                        help="with model: provider of the function (default: its effective provider)")
    p_prov.add_argument("--usage", action="store_true",
                        help="also show each active provider's plan windows and reset times")
    p_prov.add_argument("--json", action="store_true", help="JSON output")
    p_upd = sub.add_parser("updates", help="keeps the provider CLIs up to date and checks their model families")
    p_upd.add_argument("action", nargs="?", choices=("check", "run", "models", "schedule", "unschedule"),
                       help="check | install | refresh model families | schedule | unschedule")
    p_upd.add_argument("--provider", help="limit to one provider")
    p_upd.add_argument("--json", action="store_true", help="JSON output")
    p_oc = sub.add_parser("opencode", help="keeps the OpenCode CLI up to date. Without an action, shows the schedule and the "
                          "last check")
    p_oc.add_argument("action", nargs="?", choices=("check", "update", "schedule", "unschedule"),
                      help="check only | update now | update by itself every few hours (Windows task) | stop doing it")
    p_rec = sub.add_parser("record", help="records a delegation made with a native subagent (--orchestrator: a "
                           "turn of the main chat; --accepted: accepts a delivery)")
    p_rec.add_argument("--orchestrator", action="store_true", help="adds a main chat turn to the orchestrator metrics "
                       "file instead (written by the mod): --demand, --session, --model, --step and the tokens")
    p_rec.add_argument("--accepted", action="store_true", help="records the acceptance of a delivery and regenerates "
                       "delivery-metrics.md: --delivery and --demand")
    p_rec.add_argument("--agent", help="name, role or variant (e.g. coder-high); required without --orchestrator")
    p_rec.add_argument("--effort", choices=efforts, help="requested effort for this delegation")
    p_rec.add_argument("--label", help="label, e.g. t1-r1; required without --orchestrator")
    p_rec.add_argument("--demand", required=True, help="demand folder (metrics.md)")
    p_rec.add_argument("--delivery", help="plan delivery, e.g. E1: uses that delivery's route")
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
    p_rec.add_argument("--model", help="requested model (alias or model_id; with --orchestrator: API id that answered)")
    p_rec.add_argument("--provider", choices=(*execution_providers, "opencode", "antigravity"),
                       help="provider that ran the delegation")
    p_rec.add_argument("--host", help="host where the delegation ran (e.g. t3, claude-code, codex)")
    p_rec.add_argument("--t3-task", help="T3 Code delegate_task id (recorded with --host t3)")
    p_rec.add_argument("--executed-model", help="model ID reported by the execution host, e.g. T3 executedModel")
    p_rec.add_argument("--executed-effort", choices=efforts, help="effort confirmed by the host, if available")
    p_rec.add_argument("--level", help="complexity level of this delegation (default: from routes.json)")
    p_rec.add_argument("--signals", help="comma-separated complexity signals (default: from routes.json)")
    p_rec.add_argument("--step", help="with --orchestrator: demand step in which the turn happened")
    for name in CONTEXT_COMMANDS:
        for leaf in leaf_parsers(sub.choices[name]):
            leaf.add_argument("--context", metavar="NAME", help="work context of this command only; `nc` = none "
                              "(default: the demand's, the session's or the active one)")
    return parser


CONTEXT_COMMANDS = ("worktree", "t3", "demand", "session", "kb", "project", "route", "guard", "delegate", "record",
                    "status", "open", "verify")  # commands that work on a demand: their context is chosen per call (`select_context`)


def leaf_parsers(parser):
    """The parsers that take the options: the subcommands', or the command's own when it has none."""
    groups = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    return [leaf for g in groups for child in g.choices.values() for leaf in leaf_parsers(child)] or [parser]


import shutil
import json

from aidw_core.config.base import LANGUAGE_TAG_RE, default_config
from aidw_core.config.catalog import load_catalog
from aidw_core.config.context_data import context_missing
from aidw_core.config.store import load_config, save_config
from aidw_core.config.context import context_command
from aidw_core.workspace.context_selection import ContextError, select_context
from aidw_core.workspace.demands import demand_command, session_command
from aidw_core.installation.doctor import doctor, ensure_folders, ensure_tools, offer_mcp_registration, show
from aidw_core.cli.guard_commands import guard_command
from aidw_core.installation.install_claude import install, uninstall
from aidw_core.installation.install_codex import install_codex, uninstall_codex
from aidw_core.installation.install_gemini import install_gemini, uninstall_gemini
from aidw_core.installation.install_manifest import load_manifest
from aidw_core.installation.install_t3 import install_t3, uninstall_t3
from aidw_core.installation.t3_state import t3_present
from aidw_core.installation.profiles import PROFILE_NAMES, configure_workers, selected_profiles, workers_command
from aidw_core.config.functions import FUNCTION_NAMES, FUNCTIONS, effective_functions
from aidw_core.installation.provider_state import (
    WORKER_PROVIDERS, active_functions, allowed, assign_function, check_ready, clear_state,
    read_functions, read_models, read_state, set_active, set_model,
)
from aidw_core.knowledge.commands import kb_command
from aidw_core.execution.metrics import record, record_accepted, record_orchestrator
from aidw_core.installation.migration import migrate_command
from aidw_core.infra.prompts import confirm
from aidw_core.execution.providers import delegate
from aidw_core.installation.render import apply, sync_runtime
from aidw_core.infra.report import Report, heading
from aidw_core.routing.commands import host_command, models_command, route_command
from aidw_core.installation.setup import ask_context, installed_providers, wizard
from aidw_core.cli.status import open_command, status_command
from aidw_core.workspace.t3 import t3_command
from aidw_core.workspace.verify import verify_command
from aidw_core.workspace.worktrees import project_detect, worktree_command


def _provider_rows(ctx):
    active, state_error = read_state()
    allowed_names = allowed(ctx)
    rows = [{"name": "claude", "label": "Claude", "active": True, "state": "on", "reason": ""}]
    for name, meta in WORKER_PROVIDERS.items():
        is_active = name in active and name in allowed_names
        if name not in allowed_names:
            state = "blocked"
            reason = (f"blocked by context {ctx['name']}" if isinstance(ctx, dict) and ctx.get("name")
                      else "blocked by the active context")
        elif not shutil.which(meta["cli"]):
            state = "not_installed"
            reason = f"not installed: {meta['cli']} not found in PATH"
        elif is_active:
            state = "on"
            reason = ""
        else:
            state = "off"
            reason = ""
        rows.append({"name": name, "label": meta["label"], "active": is_active, "state": state, "reason": reason})
    return rows, state_error


def _functions_rows(rows, chosen, models=None) -> list[dict]:
    active = [row["name"] for row in rows if row["name"] != "claude" and row["active"]]
    effective = effective_functions(active, chosen)
    by_name = {row["name"]: row for row in rows}
    result = []
    for name in FUNCTION_NAMES:
        options = []
        for option in FUNCTIONS[name]["options"]:
            if option in ("claude", "none"):
                options.append(option)
            elif (row := by_name.get(option)) and row["state"] in ("on", "off"):
                options.append(option)
        provider = effective[name]
        model = "auto"
        if provider != "none" and isinstance(models, dict):
            picked = (models.get(name) or {}).get(provider)
            if isinstance(picked, str) and picked:
                model = picked
        result.append({"name": name, "provider": provider, "model": model, "options": options})
    return result


def _apply_update_cache(rows) -> None:
    """Families, version and new models come only from the provider-updates cache (no CLI is called here)."""
    from aidw_core.execution import provider_updates

    try:
        data = provider_updates.read_updates()
    except Exception:
        data = {}
    cached = data.get("providers") if isinstance(data, dict) else {}
    if not isinstance(cached, dict):
        cached = {}
    for row in rows:
        entry = cached.get(row["name"])
        entry = entry if isinstance(entry, dict) else {}
        families = []
        for family in entry.get("families") or []:
            if isinstance(family, dict) and family.get("family"):
                families.append({"family": family.get("family"), "label": family.get("label", ""),
                                 "model_id": family.get("model_id", "")})
        version = None
        if any(key in entry for key in ("installed", "latest", "state", "message", "at")):
            version = {key: entry.get(key, "") for key in ("installed", "latest", "state", "message", "at")}
        new_models = []
        for model in entry.get("new_models") or []:
            value = model.get("model_id") if isinstance(model, dict) else model
            if value:
                new_models.append(str(value))
        row["families"] = families
        row["version"] = version
        row["new_models"] = new_models


def providers_command(args) -> int:
    action, name, as_json = args.action, args.name, args.json
    requested = getattr(args, "provider", None)
    target_provider = getattr(args, "target_provider", None)
    if action in ("on", "off") and not name:
        message = "providers on/off needs a provider name (opencode, codex, antigravity)"
        if as_json:
            print(json.dumps({"providers": [], "functions": [], "error": message}, ensure_ascii=False))
        else:
            print(f"[error] {message}")
        return 2
    if action == "assign" and (not name or not requested):
        message = "providers assign needs a function and a provider (e.g. code codex)"
        if as_json:
            print(json.dumps({"providers": [], "functions": [], "error": message}, ensure_ascii=False))
        else:
            print(f"[error] {message}")
        return 2
    if action == "model" and (not name or not requested):
        message = "providers model needs a function and a family or auto (e.g. code terra)"
        if as_json:
            print(json.dumps({"providers": [], "functions": [], "error": message}, ensure_ascii=False))
        else:
            print(f"[error] {message}")
        return 2
    cfg = load_config()
    rep = Report(quiet=True)
    ctx = None
    context_error = ""
    if cfg:
        from aidw_core.config.context_data import load_context

        ctx = load_context(cfg, rep)
        if rep.errors:
            context_error = "\n".join(rep.errors)
    error = context_error
    if not error and action in ("on", "off"):
        if name not in WORKER_PROVIDERS:
            error = f"unknown provider {name!r} (valid: {', '.join(WORKER_PROVIDERS)})"
        elif action == "on":
            if name not in allowed(ctx):
                suffix = f" {ctx['name']}" if isinstance(ctx, dict) and ctx.get("name") else ""
                error = f"provider {name!r} is blocked by the active context{suffix}"
            else:
                error = check_ready(name)
                if not error:
                    error = set_active(name, True)
        else:
            error = set_active(name, False)
    elif not error and action == "assign":
        if name not in FUNCTIONS:
            error = f"unknown function {name!r} (valid: {', '.join(FUNCTION_NAMES)})"
        elif requested not in FUNCTIONS[name]["options"]:
            error = (f"invalid provider {requested!r} for function {name!r} "
                     f"(valid: {', '.join(FUNCTIONS[name]['options'])})")
        elif requested in WORKER_PROVIDERS:
            if requested not in allowed(ctx):
                suffix = f" {ctx['name']}" if isinstance(ctx, dict) and ctx.get("name") else ""
                error = f"provider {requested!r} is blocked by the active context{suffix}"
            else:
                error = check_ready(requested)
                if not error:
                    error = assign_function(name, requested)
        else:
            error = assign_function(name, requested)
    elif not error and action == "model":
        if name not in FUNCTIONS:
            error = f"unknown function {name!r} (valid: {', '.join(FUNCTION_NAMES)})"
        else:
            effective, effective_error = active_functions(ctx)
            provider = (target_provider or effective.get(name) or "").strip().lower()
            if effective_error:
                error = effective_error
            elif not provider or provider == "none":
                error = (f"function {name!r} has no provider; assign one with "
                         f"`aidw.py providers assign {name} codex` first")
            elif provider not in FUNCTIONS[name]["options"]:
                error = (f"invalid provider {provider!r} for function {name!r} "
                         f"(valid: {', '.join(FUNCTIONS[name]['options'])})")
            else:
                value = str(requested).strip().lower()
                if value == "auto":
                    error = set_model(name, provider, "")
                else:
                    from aidw_core.routing.families import provider_families

                    families, reason = provider_families(provider)
                    valid = [family["family"] for family in families]
                    if not valid:
                        error = (f"no model families available for {provider}"
                                 + (f": {reason}" if reason else "") + "; nothing changed")
                    elif value not in valid:
                        error = f"unknown model family {requested!r} for {provider} (valid: {', '.join(valid)})"
                    else:
                        error = set_model(name, provider, value)
    rows, state_error = _provider_rows(ctx)
    if not error and state_error:
        error = state_error
    chosen, functions_error = read_functions()
    if not error and functions_error:
        error = functions_error
    chosen_models, models_error = read_models()
    if not error and models_error:
        error = models_error
    functions = _functions_rows(rows, chosen, chosen_models)
    _apply_update_cache(rows)
    if args.usage:
        from aidw_core.execution.quotas import usage as quota_usage

        active = [row["name"] for row in rows if row["name"] != "claude" and row["active"]]
        results = {}
        if active:
            try:
                results = quota_usage(active)
            except Exception:
                results = {name: {"plan": "", "windows": {}, "error": "unexpected answer"} for name in active}
        for row in rows:
            if row["name"] in results:
                row["usage"] = results[row["name"]]
    if as_json:
        print(json.dumps({"providers": rows, "functions": functions, "error": error}, ensure_ascii=False))
    else:
        if error:
            print(f"[error] {error}")
        for row in rows:
            suffix = f" ({row['reason']})" if row["reason"] else ""
            print(f"  {row['name']:<12} {row['label']:<12} {row['state']:<14}{suffix}")
            if args.usage and "usage" in row:
                _print_usage(row["usage"])
        print("  functions:")
        for function in functions:
            line = f"    {function['name']:<15} {function['provider']}"
            if function.get("model") and function["model"] != "auto":
                line += f"  {function['model']}"
            print(line)
    return 1 if error else 0


def _print_usage(usage_data: dict) -> None:
    """One line per quota window: how much is used and when it renews."""
    error = usage_data.get("error")
    if error:
        print(f"      error: {error}")
        return
    windows = usage_data.get("windows") or {}
    for name in ("5h", "7d", "30d"):
        window = windows.get(name)
        if not isinstance(window, dict):
            continue
        resets = window.get("resetsAt") or ""
        tail = f", resets {resets}" if resets else ""
        percent = window.get("percent", 0)
        print(f"      {name:<4} {float(percent):.1f}% used{tail}")


def dispatch(args):
    command = args.command or "setup"
    if command == "record" and args.orchestrator:
        if not args.session:
            print(json.dumps({"ok": False, "error": "record --orchestrator needs --session"}))
            return 1
        return record_orchestrator(args)  # on every turn: without loading the catalog or the configuration
    if command == "record" and args.accepted:
        return record_accepted(args)
    if command == "migrate":
        return migrate_command(args.apply, args.json)
    if command == "workers":
        return workers_command(args.mode, args.profile, args.usage)
    if command == "providers":
        return providers_command(args)
    if command == "updates":
        from aidw_core.execution.provider_updates import updates_command
        return updates_command(getattr(args, "action", None), getattr(args, "provider", "") or "",
                               bool(getattr(args, "json", False)))
    if command == "opencode":
        if args.action in ("schedule", "unschedule"):
            from aidw_core.execution.provider_updates import updates_command
            return updates_command(args.action)
        from aidw_core.execution.opencode_update import opencode_command
        return opencode_command(args.action)
    if command == "host":
        return host_command(load_config(), args)
    if command == "record" and not (args.agent and args.label):
        print(json.dumps({"ok": False, "error": "record needs --agent and --label (or --orchestrator/--accepted)"}))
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
    if command in CONTEXT_COMMANDS:
        try:
            cfg = select_context(cfg, args)
        except ContextError as error:
            print(json.dumps(error.data, ensure_ascii=False))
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
    if command == "verify":
        return verify_command(cfg, args)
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
        targets = selected_profiles(args.profile, args.provider, manifest_now,
                                    t3_is_installed=t3_present())

        if args.workers and targets == ("t3",):
            print("[error] T3 uses its own delegation tools. Select a native profile for --workers.")
            return 1
        if not configure_workers(targets, args.workers, True):
            return 1

        def run_installers(dry):
            ok = True
            if "claude" in targets:
                ok = install(cfg, catalog, dry, args.force, args.skip_cli, args.mcp)
            if "codex" in targets:
                ok = install_codex(cfg, catalog, dry, args.force) and ok
            if "antigravity" in targets:
                ok = install_gemini(cfg, catalog, dry, args.force) and ok
            if "t3" in targets:
                ok = install_t3(cfg, catalog, dry, args.force) and ok
            return ok

        # Check every selected provider before writing runtime.json or the first provider.
        if not args.dry_run:
            with redirect_stdout(StringIO()) as preview:
                ready = run_installers(True)
            if not ready:
                print(preview.getvalue(), end="")
                return 1
        # T3 owns its isolated instructions.  Native profiles retain the
        # shared run-time state generated by the historical install command.
        if any(profile != "t3" for profile in targets):
            heading("Run-time state (.aidw)" + (" (dry-run)" if args.dry_run else ""))
            if not sync_runtime(cfg, catalog, args.dry_run, Report()):
                return 1
        return 0 if run_installers(args.dry_run) and configure_workers(targets, args.workers, args.dry_run) else 1
    if command == "uninstall":
        targets = selected_profiles(args.profile, args.provider, load_manifest(),
                                    t3_is_installed=t3_present(), uninstall=True)

        if not configure_workers(targets, "native", True):
            return 1
        if "claude" in targets:
            error = clear_state(True)
            if error:
                print(f"[error] {error}")
                return 1

        def run_uninstallers(dry):
            ok = True
            if "t3" in targets:
                ok = uninstall_t3(dry) and ok
            if "antigravity" in targets:
                ok = uninstall_gemini(dry) and ok
            if "codex" in targets:
                ok = uninstall_codex(dry) and ok
            if "claude" in targets:
                ok = uninstall(dry, args.skip_cli) and ok
            return ok

        # As with install, run every selected preflight before the first
        # deletion.  A dry-run itself is that single validation pass.
        if not args.dry_run:
            with redirect_stdout(StringIO()) as preview:
                ready = run_uninstallers(True)
            if not ready:
                print(preview.getvalue(), end="")
                return 1
        if args.dry_run:
            return 0 if run_uninstallers(True) and configure_workers(targets, "native", True) else 1
        if not (run_uninstallers(False) and configure_workers(targets, "native", False)):
            return 1
        if "claude" in targets:
            error = clear_state(False)
            if error:
                print(f"[error] {error}")
                return 1
        return 0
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
