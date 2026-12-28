# context use

`aidw.py` lives in `{{root}}` (the AiDW root). Run the commands exactly as `python "{{root}}/aidw.py" ...`, with the quotes: that is the form the permission rules allow. Talk to the user in the AiDW UI language (`[ui] language`, shown by `python "{{root}}/aidw.py" status --agents`).

1. **Which context:** what the user asked for. If they did not say or the name does not match, run
   `python "{{root}}/aidw.py" context list` and ask with the options (empty = no context).
2. **Is it for one demand only?** Then do not switch: `/aidw <mode> -<name> <request>` uses the context in that chat
   only (`-NC` for none). This command changes the default of the machine. Open demands are not affected in Claude
   Code: each one keeps its own context.
3. **Validate:** `python "{{root}}/aidw.py" context check <name>`. On error, show the errors and stop — do not switch
   to a broken context. Warnings: show them and continue.
4. **Switch:** `python "{{root}}/aidw.py" context use <name>`. It records the active context in `state/config.json`
   (`aidw.config.toml` is not touched), runs `apply` and, if the AiDW is installed, `install`. In Claude Code the
   plugin is the same for every context: what changes is the default and the permissions that run without a prompt.
   In Codex and Antigravity, the agents and the skills are generated again with the new context.
5. **Result:** say which context is active and that it applies to **new chats** (a chat already in a demand keeps that
   demand's context). On error,
   show the command's message; do not try to work around it.
