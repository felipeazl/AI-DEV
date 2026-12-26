# Provedores e T3 Code (T3 Code, Claude Code, Codex, Gemini, Antigravity)

O AiDW é um fluxo multi-provedor com suporte para **T3 Code** (orquestração entre provedores e painel de diff por
demanda), **Claude Code**, **Codex CLI**, **Gemini CLI** e **Antigravity** (além de adaptadores CLI fora do T3).

> **O que cada ambiente entrega.** O **Claude Code** roda o plugin `aidw` com hooks nativos, regras de permissão
> (`~/.claude/settings.json`) e `/aidw diff`. O **T3 Code** adiciona roteamento entre provedores (`delegate_task`) para
> Claude, Codex e Gemini/Antigravity, com uma thread e painel de diff dedicados por demanda. No **Codex CLI** (`install
> --provider codex`) e no **Gemini CLI** (`install --provider gemini`), o AiDW instala agentes, skills/modos e extensão
> — permissões e sandbox continuam com cada CLI. O **Antigravity** descobre automaticamente as skills instaladas em
> `~/.agents/skills/aidw-*` e é mapeado para o provedor `gemini` (`provider_instance_id: "antigravity"`) dentro do T3 Code.

## Roteamento por host

No T3, o chat planeja, revisa, define o roteiro de QA e acompanha os testes manuais. Busca, pesquisa, documentação, implementação, massas e testes automáticos usam DeepSeek Flash pelo OpenCode Go em `variant=high`; depois de 2 falhas seguidas do papel na mesma entrega, o `route` sobe para `variant=max` quando o catálogo oferece (senão fica em High com aviso). Sem essa capacidade, a delegação para. No Codex e Antigravity, o chat do host planeja e revisa. Por complexidade crescente, o Codex usa Luna, Terra e Sol para implementar. O Antigravity usa Helium em medium ou high.

No Claude Code, o chat sempre orquestra. Com o OpenCode ligado, ele também planeja e revisa. Três provedores de CLI podem ser ligados para a máquina com `/aidw providers` (ou `python aidw.py providers on <nome>`, ou o painel Provedores):

- O **OpenCode** roda o explorer, o coder, o documenter e a massa de testes e os testes automáticos do QA, no DeepSeek Flash High (Max depois de 2 falhas seguidas do papel na mesma entrega). Com ele ligado, o chat também mantém planejamento, revisão e planejamento de QA inline. Cada entrega aceita tem o uso e o custo em `delivery-metrics.md` (`record --accepted --delivery E1`).
- O **Codex** dá a segunda opinião do revisor em entregas de nível padrão e complexo: uma vez por entrega, na 1ª rodada, só leitura, em paralelo com a revisão.
- O **Antigravity** faz a pesquisa na web do pesquisador, só leitura (`agy`).

Desligados, esses papéis ficam com os agentes nativos do Claude; sem o OpenCode, o plano e a revisão também vão para eles. A mudança vale para todos os chats do Claude Code da máquina já na próxima delegação, e o que está rodando termina normalmente. As cotas dos ligados ficam em `providers --usage` e no painel Provedores ([commands.md](commands.md#provedores-no-claude-code)).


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
| Regras de permissão do AiDW (`~/.claude/settings.json`) | ✅ | — (`--settings` nega `write_file(*)` e `command(*)` para papéis de leitura) | — (sandbox e aprovações do seu Codex) |
| Guard: agente só-leitura e `AIDW-TEST` | ✅ hooks do plugin + `aidw.py guard` | ✅ `aidw.py guard` em execução entre provedores | ✅ `aidw.py guard` em execução entre provedores |
| MCP e ferramentas limitados por agente | ✅ `tools`/`disallowedTools` do subagente | — (config do `~/.gemini`) | — (config do `~/.codex/config.toml`) |
| Métricas (`metrics.md`) | ✅ `aidw.py record` | ✅ `aidw.py record` (via T3) | ✅ `aidw.py record --codex-task` |
| Mods: faixa e painéis, métricas sozinhas, travas pelo `routes.json`, filtro de segredos | ✅ `aidw-mods` ([mods.md](mods.md)) | — | — |
| Levar o chat ao worktree (`/aidw diff`) | ✅ | — (painel de diff do T3 Code quando no T3) | — (`python aidw.py open --provider codex --demand <id>`, ou painel de diff do T3) |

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
- Ligado como provedor no Claude Code, o **Antigravity** roda o pesquisador no `agy` só leitura: escrita e terminal
  são negados.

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

### Catálogo nativo do Antigravity

Para conferir a rota nativa, execute `python aidw.py route --host antigravity --role coder --no-save --json`.
Quando fornecidas, as capacidades explícitas de Gemini têm prioridade. Em seguida o AiDW consulta
`~/.gemini/models_cache.json`, a lista `AIDW_GEMINI_MODELS` separada por vírgulas e, no perfil padrão,
`agy models`. Com `GEMINI_HOME` personalizado, forneça o catálogo desse perfil.

Se o Antigravity listar variantes por esforço, a rota usa o identificador completo anunciado pela CLI,
como `gemini-4-hydrogen-high`. O T3 continua usando o modelo e a opção `thought_level` separadamente.
O `install --provider gemini` usa a rota padrão de cada papel. Sem catálogo ou sem a família necessária,
a instalação para antes de gravar. Confira `agy models` e a configuração `[models.gemini]`.

### Agentes e effort

O `install` gera apenas os **7 agentes base** (`~/.codex/agents/aidw-<nome>.toml` no Codex, `aidw:<nome>` no Claude,
`aidw-<nome>` no Gemini). O Codex grava os padrões de cada papel no momento da instalação.
A instalação consulta `~/.codex/models_cache.json` e usa o catálogo local quando o cache está ausente.
Cada papel usa a rota `standard` do contexto, respeitando o piso e os esforços aceitos.
Um modelo Codex explícito no agente tem preferência. Se faltar uma família necessária no cache,
a instalação para antes de gravar os agentes.
O `aidw.py route` calcula a escolha de cada tarefa. Se o host fixar modelo e esforço pelo papel,
uma rota diferente não garante a troca. Confira as alterações com `install --provider codex --dry-run`
e reinstale após mudanças no catálogo ou na configuração.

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

Um destino existente sem registro no manifesto bloqueia a instalação mesmo com conteúdo idêntico. `--force` sobrescreve arquivos alterados ou sem registro e permite que o `uninstall` os remova se permanecerem inalterados. Guarde uma cópia dos arquivos manuais antes de usar essa opção. Manifestos inválidos e links no caminho de destino bloqueiam a instalação mesmo com `--force`.
