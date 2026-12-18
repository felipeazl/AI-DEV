# Provedores e T3 Code (T3 Code, Claude Code, Codex, Gemini, Antigravity)

O AiDW é um fluxo multi-provedor com suporte para **T3 Code** (orquestração entre provedores e painel de diff por
demanda), **Claude Code**, **Codex CLI**, **Gemini CLI** e **Antigravity** (além de adaptadores CLI fora do T3).

> **O que cada ambiente entrega.** O **Claude Code** roda o plugin `aidw` com hooks nativos, regras de permissão
> (`~/.claude/settings.json`) e `/aidw diff`. O **T3 Code** adiciona roteamento entre provedores (`delegate_task`) para
> Claude, Codex e Gemini/Antigravity, com uma thread e painel de diff dedicados por demanda. No **Codex CLI** (`install
> --provider codex`) e no **Gemini CLI** (`install --provider gemini`), o AiDW instala agentes, skills/modos e extensão
> — permissões e sandbox continuam com cada CLI. O **Antigravity** descobre automaticamente as skills instaladas em
> `~/.agents/skills/aidw-*` e é mapeado para o provedor `gemini` (`provider_instance_id: "antigravity"`) dentro do T3 Code.

## Comparação

| | Claude Code | Gemini CLI / Antigravity | Codex |
|---|---|---|---|
| O que o `install` entrega | plugin `aidw` (7 agentes base, skills, modos, hooks) e regras no `~/.claude/settings.json` | extensão `~/.gemini/extensions/aidw/` (Gemini CLI: `gemini-extension.json`, `GEMINI.md`, 7 subagentes, modos, skills, referências); Antigravity lê `~/.agents/skills/aidw-*` | **só** os 7 agentes `aidw-*` (`~/.codex/agents/aidw-<nome>.toml`) e as skills `aidw-*` (`~/.agents/skills`) |
| Chamar o orquestrador | `/aidw <modo ou texto>`, `/aidw:list`, `/aidw:done` | `GEMINI.md` + instruções dos modos `/aidw` (Gemini CLI) / skills `aidw*` (Antigravity) | `$aidw <modo ou texto>`, `$aidw-list`, `$aidw-done` |
| Comandos do usuário | só os 3 acima no menu `/` (`knowledge`, `context` e skills dos agentes ficam ocultos) | modos e skills da extensão | toda skill `$aidw-*` aparece (o Codex não esconde skill) |
| Agentes | 7 agentes base `aidw:<nome>` (modelo e effort roteados por delegação) | 7 agentes base `aidw-<nome>` | 7 agentes base `aidw-<nome>` (`model` e `model_reasoning_effort` em cada TOML) |
| Modelos | apelidos `opus`, `sonnet`, `haiku` (sempre o mais novo da família) | régua `carbon`, `neon`, `hydrogen` do cache/T3 | `sol`, `terra`, `luna` via `~/.codex/models_cache.json` / T3 |
| Workflows (`development`, `pr-review`, `survey`), QA, revisão | ✅ | ✅ (pelos modos e skills) | ✅ (pelas skills) |
| Abrir e retomar demanda | ✅ | ✅ | ✅ |
| Worktree por demanda (inclusive `--pr`) | ✅ | ✅ | ✅ (o sandbox pede aprovação no `worktree create`) |
| Regras de permissão do AiDW (`~/.claude/settings.json`) | ✅ | — (`--approval-mode plan` em só-leitura) | — (sandbox e aprovações do seu Codex) |
| Guard: agente só-leitura e `AIDW-TEST` | ✅ hooks do plugin + `aidw.py guard` | ✅ `aidw.py guard` em execução entre provedores | ✅ `aidw.py guard` em execução entre provedores |
| MCP e ferramentas limitados por agente | ✅ `tools`/`disallowedTools` do subagente | — (config do `~/.gemini`) | — (config do `~/.codex/config.toml`) |
| Métricas (`metrics.md`) | ✅ `aidw.py record` | ✅ `aidw.py record` (via T3 / executor) | ✅ `aidw.py record --codex-task` |
| Levar o chat ao worktree (`/aidw diff`) | ✅ | — (painel de diff do T3 Code quando no T3) | — (`python aidw.py open --provider codex --demand <id>`, ou painel de diff do T3) |

## Execução entre provedores (no T3 Code vs fora do T3)

O `aidw.py route` escolhe provedor, modelo, effort e método (`native`, `t3` ou `executor`) antes de cada delegação:

- **Mesmo provedor do chat (`native`):** roda como subagente nativo do CLI (`Agent` no Claude com `model`/`effort`,
  `spawn_agent` no Codex, subagente no Gemini), e o orquestrador registra o `metrics.md` com `aidw.py record`.
- **Outro provedor dentro do T3 Code (`t3`):**
  1. O hook `SessionStart` roda `aidw.py host` (detectando `t3-code` em `startup`, ou em `compact`/`resume` só quando está no modo orquestrador).
  2. `orchestrator_capabilities` é salvo em `state/t3-capabilities.json`, lido automaticamente por `aidw.py models` e `aidw.py route`.
  3. Para papéis só-leitura (`explorer`, `researcher`, `planner`, `reviewer`, `qa`, `documenter`), o orquestrador tira `aidw.py guard snapshot` antes de `delegate_task` e roda `aidw.py guard check` depois — se houver alteração, retorna `state: "agent_wrote"` (`HUMAN_APPROVAL`).
  4. `aidw.py record --host t3 --t3-task <id> --provider <p>` grava a delegação no `metrics.md`.
  5. Uma demanda de código roda numa thread própria do T3, em worktrees que o T3 cria (`worktree t3-launch` /
     `adopt`; veja [Demandas e worktrees](demands-and-worktrees.md#t3-code-uma-thread-por-demanda)).
- **Outro provedor fora do T3 Code (`executor`):**
  O orquestrador roda `aidw.py delegate --provider <claude|codex|gemini> --worktree <wt>`. Adaptadores uniformes executam
  `claude -p --disallowedTools ...`, `codex exec -s read-only` ou `gemini -p --approval-mode plan`, aplicando
  `aidw.py guard` automaticamente em papéis só-leitura e gravando o `metrics.md`.

### Usar no Gemini CLI e no Antigravity

```powershell
python aidw.py install --provider gemini
```

Instala a extensão do AiDW para o Gemini CLI em `~/.gemini/extensions/aidw/` (`gemini-extension.json`, `GEMINI.md`, os
7 agentes base, modos, skills e referências). `aidw.py uninstall --provider gemini` remove só o que o `install` acrescentou.

Para o **Antigravity**:
- Dentro do **T3 Code**, o Antigravity aparece como `provider_instance_id: "antigravity"` e é roteado pelo `aidw.py route`
  sob o provedor `gemini` (régua `carbon` / `neon` / `hydrogen`).
- No **Antigravity** direto, as skills em `~/.agents/skills/aidw-*` instaladas por `python aidw.py install --provider codex`
  são descobertas automaticamente (todas geradas com frontmatter YAML válido entre aspas).

## Usar o AiDW no Codex

```powershell
python aidw.py install --provider codex              # agentes e skills aidw-*
python aidw.py open --provider codex --demand 1234   # a sessão no worktree da demanda
```

- **`multi_agent_v2`:** o orquestrador chama os agentes com `spawn_agent`, que precisa dessa feature. O
  `python aidw.py open --provider codex` passa `--enable multi_agent_v2`; abrindo o Codex de outro jeito, ligue no seu
  `~/.codex/config.toml` (`[features]` → `multi_agent_v2 = true`). O `install` e o `doctor` avisam quando falta.
- **Pastas:** o `python aidw.py open` inicia o Codex no worktree da demanda (`-C`) e acrescenta a pasta do AiDW (`--add-dir`),
  onde ficam os artefatos da demanda. Escrever em qualquer outra pasta pede a aprovação do sandbox.
- **Worktree:** o `worktree create` grava no `.git` do repositório, que o sandbox do Codex deixa só leitura: aprove esse
  comando. Os agentes não fazem commit (você faz).
- **Proteção:** sem as regras e os hooks do AiDW, valem só as aprovações do Codex. Confira com cuidado commit, push, SQL
  de escrita e toda ação travada antes de aprovar.
- **MCPs:** os agentes usam os MCPs que você registrou no Codex (`codex mcp add …`), sem limite por agente.
- **Métricas:** o orquestrador roda `aidw.py record --codex-task <task_name>`, que lê o consumo real da sessão do
  subagente.

### Agentes e effort

O `install` gera apenas os **7 agentes base** (`~/.codex/agents/aidw-<nome>.toml` no Codex, `aidw:<nome>` no Claude,
`aidw-<nome>` no Gemini). Cada TOML do Codex fixa o equivalente do tier no `config/models.toml` e o effort padrão,
enquanto o `aidw.py route` escolhe `model` e `effort` dinamicamente por delegação no Claude, no T3 Code ou pelo executor.

### Instalação antiga

Instalações anteriores punham no Codex o perfil `aidw` (`~/.codex/aidw.config.toml`), as regras
(`~/.codex/rules/aidw.rules`) e hooks do AiDW no `~/.codex/hooks.json`. O `install --provider codex` de hoje remove os
três (no `hooks.json`, só os grupos do AiDW), e o `doctor` avisa se sobrou algum.

- **Delegação nativa (`native`):** quando o papel roda no mesmo provedor do chat:
  - **Claude:** a ferramenta `Agent` apontando para um dos 7 agentes base (`aidw:<nome>`), passando `model` e `effort`
    escolhidos por `aidw.py route`. O `omitClaudeMd` evita carregar regras não relacionadas do orquestrador, e o
    orquestrador roda `aidw.py record` após cada delegação.
  - **Codex:** `spawn_agent` com o papel base (`aidw-<nome>`), exigindo `multi_agent_v2`; o orquestrador roda
    `aidw.py record --codex-task`.
  - **Gemini CLI:** subagente nativo definido em `~/.gemini/extensions/aidw/agents/`.

## Modo executor (`executor`)

Quando um papel usa outro provedor fora do T3 Code, o AiDW executa `aidw.py delegate --provider <claude|codex|gemini>`
com um adaptador uniforme por provedor (`run_cli_adapter` / `ADAPTERS`). Cada adaptador aplica limites só-leitura nos
papéis só-leitura (`--disallowedTools` no Claude, `-s read-only` no Codex, `--approval-mode plan` no Gemini), roda
`aidw.py guard` com `--worktree`, lê a saída JSON estruturada e grava o `metrics.md`.

## Navegador

- **Claude:** o qa testa primeiro pelo MCP do Playwright ou do Chrome DevTools (navegador limpo, logado com o usuário
  de teste); Claude in Chrome (o seu Chrome, já logado) só quando nenhum dos dois funciona, com o motivo no passo.
- **Codex:** no app desktop, `@Chrome` (a extensão do Codex no seu Chrome, logado) e `@Browser` (o navegador do app,
  para páginas locais e públicas); no CLI, o Playwright, se estiver no seu Codex.
- O qa usa o que tiver; se o subagente não conseguir usar nenhum, devolve o critério ao orquestrador, que testa no
  navegador dele e debate o resultado com você.

## Limites do Codex

Além do que é exclusivo do Claude Code (acima):

- Não há ferramenta para mudar a pasta da sessão nem acrescentar uma no meio da conversa: o `/aidw diff` e as pastas da
  sessão não existem lá. O `python aidw.py open --provider codex` abre já no worktree (com `--app`, no app desktop).
- Os worktrees que o app do Codex cria são dele (`$CODEX_HOME/worktrees`); os da demanda são do AiDW e abrem pelo
  `python aidw.py open`.
- Se o `node` do PATH mora no perfil do usuário (ex.: nvm), o sandbox do Codex não o lê: instale o Node fora do perfil
  (ex.: em Program Files) para os builds.

## O que é gerado

Nada disso é versionado.

| Arquivo | Gerado por | Conteúdo |
|---|---|---|
| `.aidw/marketplace/plugins/aidw/` | `install` | O plugin: 7 agentes base, skills, a entrada `skills/aidw` (roteador + `modes/`) e o `list`, referências, hooks (incluindo o hook `SessionStart` de host T3) |
| `.aidw/install-manifest.json` | `install` | O que o install acrescentou no Claude, Codex e Gemini (para o `uninstall` remover só isso) |
| `~/.claude/settings.json` (merge) | `install` | Regras `deny`/`ask`/`allow`, pastas liberadas e `env`, só os itens do AiDW |
| `~/.gemini/extensions/aidw/` | `install --provider gemini` | Extensão Gemini CLI (`gemini-extension.json`, `GEMINI.md`, 7 agentes, modos, skills, referências) |
| `~/.codex/agents/aidw-*.toml`, `~/.agents/skills/aidw-*` | `install --provider codex` | 7 agentes base e skills — e só isso |
| `state/worktrees.json`, `state/sessions.json`, `state/t3-capabilities.json`, `<demanda>/routes.json` | comandos e hooks | Registro de worktrees, sessões no modo orquestrador, cache de capabilities T3 e decisões de roteamento |

Garantias: tudo é validado antes de gravar; sem mudança, nada é gravado; só arquivos gerados pelo AiDW são removidos; um
arquivo gerado editado à mão faz o `install` parar (a não ser com `--force`).
