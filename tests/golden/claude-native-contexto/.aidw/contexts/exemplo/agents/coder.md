## Runtime (context)

- Project dirs (search here for repositories): `C:/pasta-de-teste-inexistente`
- State dir: `<ROOT>/contexts/exemplo/demandas`
- Context: `exemplo` — Contexto de exemplo para os testes
- Knowledge base: `<ROOT>/contexts/exemplo/conhecimento` (index: `index.md`) — `python "<ROOT>/aidw.py" kb show <system|note>` prints a note with its links and backlinks; `python "<ROOT>/aidw.py" kb search <words>` finds notes
- Environments, from the furthest to the closest to production: `DEV` → `QA` → `PROD`
- Test environment: `DEV` by default; `QA` only for a step that cannot be proved there — proposed with the reason, for that case only, never as the new default
- Explore in: `DEV`, `QA` — every one of them; when they disagree, trust the one with more data and, in a tie, the one closest to production
- Language: write your reports in English (`en`); file names stay in English.

## Skills

Procedures you use in your process. Invoke one with the `Skill` tool when the step needs it; those marked *loaded* are already in your context — do not invoke them again.

- `skill-exemplo` — read `<ROOT>/.aidw/contexts/exemplo/skills/skill-exemplo/SKILL.md` and follow it when the step needs it (it is not in the `Skill` tool)

## Reference (read on demand)

Not loaded up front, to keep your context small. Read a file only when its topic applies to the task.

- `<ROOT>/contexts/exemplo/reference/ref.md` — precisar da referência de exemplo

# CONTEXT POLICIES

<!-- source: contexts/exemplo/policies/regra.md -->

# Policy — exemplo

Regra de policy do contexto de exemplo.

<!-- source: contexts/exemplo/policies/sob-demanda.md -->

# Policy — sob demanda (exemplo)

Regra que o orquestrador lê só na etapa certa; os agentes recebem inteira. TEXTO-POLICY-SOB-DEMANDA.

# CONTEXT: Contexto de exemplo para os testes

<!-- source: contexts/exemplo/shared/guia.md -->

# Guia compartilhado de exemplo

Regra comum a vários agentes.

<!-- source: contexts/exemplo/agents/coder.md -->

# Codificador — contexto de exemplo

Regra específica do codificador neste contexto.

## Systems

Where each system lives and how to validate it. Use these commands as given; do not search for other build tools. `<repo>` is the demand's worktree (the repo itself only when there is none). *Depends on*: when a change consumes one of these, inspect its contract (endpoints, enums, events) in that repo before planning. *Knowledge*: the system's note in the knowledge base — what earlier demands learned (architecture, contracts, traps, decisions). Read it before exploring or changing that system and follow its `[[links]]` only as far as the task needs; when the code disagrees, trust the code and report the difference. A note describes how the code **is**, legacy deviations included — a fact, not a rule: which pattern new code follows is decided by the team's guidelines and the policies, never by a note alone.
