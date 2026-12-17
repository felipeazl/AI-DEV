---
name: aidw-exit
description: "[AiDW] Only inside a demand run by the AiDW orchestrator. Ends AiDW orchestrator mode in this session."
---

Leave AiDW orchestrator mode. If a demand is open in this session, record where it stopped: `python "<ROOT>/aidw.py" demand set <id> --status paused --note "<next step>"` and, if it helps, a short `state.md` in its folder. Then answer normally, without the orchestrator rules, until `$aidw-go` is called again (it resumes from the recorded step). Answer the user in English (`en`).
