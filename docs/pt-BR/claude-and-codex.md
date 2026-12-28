# Provedores e T3 Code (T3 Code, Claude Code, Codex, Gemini, Antigravity)

O AiDW é um fluxo multi-provedor com suporte para **T3 Code** (orquestração entre provedores e painel de diff por
demanda), **Claude Code**, **Codex CLI** e **Antigravity** (além de adaptadores CLI fora do T3).

> **O que cada ambiente entrega.** O **Claude Code** roda o plugin `aidw` com hooks nativos, regras de permissão
> (`~/.claude/settings.json`) e `/aidw diff`. O **T3 Code** adiciona roteamento entre provedores (`delegate_task`) para
> Claude, Codex e Gemini/Antigravity, com uma thread e painel de diff dedicados por demanda. No **Codex CLI** (`install
> --provider codex`) e no **Antigravity** (`install --provider antigravity`, um plugin lido pelo app e pelo `agy`), o AiDW
> instala seus agentes e skills — permissões e sandbox continuam com cada ferramenta. Dentro do T3 Code, o Antigravity é
> o provedor `gemini` (`provider_instance_id: "antigravity"`).

## Roteamento por host

No T3, o chat planeja, revisa, define o roteiro de QA e acompanha os testes manuais. Valem as mesmas funções, provedores ligados e modelos do painel, com o modelo vindo das capabilities do provedor; planejador, revisor e planejamento de QA seguem inline. Com só o OpenCode ligado e nada escolhido, o trabalho delegado usa DeepSeek Flash pelo OpenCode Go em `variant=high`, subindo para `variant=max` depois de 2 falhas seguidas quando o catálogo oferece (senão fica em High com aviso). Provedor desligado ou ausente das capabilities para a rota com o nome dele.

No Codex e no Antigravity, o chat do host planeja, projeta e revisa. Eles usam só os próprios modelos: planejador, revisor e planejamento de QA ficam inline, todo papel delegado tem teto `mid` (nunca a família de topo do chat) e a complexidade sobe o effort. O coder roda `fast`/`mid`/`mid` com efforts `medium`/`high`/`xhigh` — Luna/Terra no Codex e Helium no Antigravity, limitados ao que o modelo aceita. O chat orquestra, projeta e revisa; o trabalho pesado vai para os agentes, em modelos mais baratos do que o do chat.

No Claude Code, o chat sempre orquestra. Com o OpenCode ligado, ele também planeja e revisa. Três provedores de CLI podem ser ligados para a máquina com `/aidw providers` (ou `python aidw.py providers on <nome>`, ou o painel Provedores):

- O **OpenCode** roda o explorer, o coder, o documenter e a massa de testes e os testes automáticos do QA, no DeepSeek Flash High (Max depois de 2 falhas seguidas do papel na mesma entrega). Com ele ligado, o chat também mantém planejamento, revisão e planejamento de QA inline. Cada entrega aceita tem o uso e o custo em `delivery-metrics.md` (`record --accepted --delivery E1`).
- O **Codex** dá a segunda opinião do revisor em entregas de nível padrão e complexo: uma vez por entrega, na 1ª rodada, só leitura, em paralelo com a revisão.
- O **Antigravity** faz a pesquisa na web do pesquisador, só leitura (`agy`).

Desligados, esses papéis ficam com os agentes nativos do Claude; sem o OpenCode, o plano e a revisão também vão para eles. A mudança vale para todos os chats do Claude Code da máquina já na próxima delegação, e o que está rodando termina normalmente. As cotas dos ligados ficam em `providers --usage` e no painel Provedores ([commands.md](commands.md#provedores-no-claude-code)).

Cada função escolhe o provedor com `python aidw.py providers assign <função> <provedor>` (um provedor de CLI é ligado junto no mesmo comando); `providers --json` lista o provedor efetivo e as opções de cada função:

| Função | Papel | Opções | Padrão |
|---|---|---|---|
| `explore` | explorer | `claude`, `opencode`, `codex`, `antigravity` | `opencode` |
| `code` | coder | `claude`, `opencode`, `codex` | `opencode` |
| `docs` | documenter | `claude`, `opencode`, `codex` | `opencode` |
| `tests` | QA com `--qa-task data\|automated` | `claude`, `opencode`, `codex` | `opencode` |
| `research` | researcher | `claude`, `antigravity` | `antigravity` |
| `second_opinion` | reviewer com `--second-opinion` | `none`, `codex`, `antigravity` | `codex` |

A escolha salva cai para `claude` (`none` em `second_opinion`) enquanto o provedor estiver desligado, bloqueado ou fora por `--without`, e volta a valer ao religar. Cada função também tem uma família de modelo (`python aidw.py providers model <função> <família|auto>`): `auto` mantém as regras de hoje; a família escolhida substitui a do tier no provedor efetivo e mantém o effort (limitado aos efforts do modelo). O texto dos prompts e os detalhes estão em [commands.md](commands.md#provedores-no-claude-code).


## Comparação

| | Claude Code | Antigravity | Codex |
|---|---|---|---|
| O que o `install` entrega | plugin `aidw` (7 agentes base, skills, modos, hooks) e regras no `~/.claude/settings.json` | o plugin `aidw` em `~/.gemini/config/plugins/aidw/`: 5 subagentes, a skill `aidw` (modos, referências e as instruções de plano e revisão para o chat), as skills `aidw-*` e os servidores MCP | **só** os 7 agentes `aidw-*` (`~/.codex/agents/aidw-<nome>.toml`) e as skills `aidw-*` (`~/.agents/skills`) |
| Chamar o orquestrador | `/aidw <modo ou texto>`, `/aidw:list`, `/aidw:done` | `/aidw <modo ou texto>`, `/aidw-list`, `/aidw-done` | `$aidw <modo ou texto>`, `$aidw-list`, `$aidw-done` |
| Comandos do usuário | só os 3 acima no menu `/` (`knowledge`, `context` e skills dos agentes ficam ocultos) | as skills `aidw*` do plugin | toda skill `$aidw-*` aparece (o Codex não esconde skill) |
| Agentes | 7 agentes base `aidw:<nome>` (modelo e effort roteados por delegação) | 5 subagentes `aidw-<nome>`; o chat planeja e revisa | 7 agentes base `aidw-<nome>` (`model` e `model_reasoning_effort` em cada TOML) |
| Modelos | apelidos `opus`, `sonnet`, `haiku`, `fable` (sempre o mais novo da família; uma família pode ser escolhida por função) | famílias do Gemini pelo `agy models`; o modelo exato vai em cada `invoke_subagent`, papéis delegados com teto `mid` | `terra`, `luna` via `~/.codex/models_cache.json` (papéis delegados com teto `mid`, nunca `sol`/`astra`) |
| Workflows (`development`, `pr-review`, `survey`), QA, revisão | ✅ | ✅ (pelos modos e skills) | ✅ (pelas skills) |
| Abrir e retomar demanda | ✅ | ✅ | ✅ |
| Worktree por demanda (inclusive `--pr`) | ✅ | ✅ | ✅ (o sandbox pede aprovação no `worktree create`) |
| Regras de permissão do AiDW (`~/.claude/settings.json`) | ✅ | — (`--settings` nega `write_file(*)` e `command(*)` para papéis de leitura) | — (sandbox e aprovações do seu Codex) |
| Guard: agente só-leitura e `AIDW-TEST` | ✅ hooks do plugin + `aidw.py guard` | ✅ `aidw.py guard` em execução entre provedores | ✅ `aidw.py guard` em execução entre provedores |
| MCP e ferramentas limitados por agente | ✅ `tools`/`disallowedTools` do subagente | — (config do `~/.gemini`) | — (config do `~/.codex/config.toml`) |
| Métricas (`metrics.md`) | ✅ `aidw.py record` | ✅ `aidw.py record` (sem tokens: o Antigravity não informa) | ✅ `aidw.py record --codex-task` |
| Mods: faixa e painéis, métricas sozinhas, travas pelo `routes.json`, filtro de segredos | ✅ `aidw-mods` ([mods.md](mods.md)) | — | — |
| Levar o chat ao worktree (`/aidw diff`) | ✅ | — (painel de diff do T3 Code quando no T3) | — (`python aidw.py open --provider codex --demand <id>`, ou painel de diff do T3) |

### Usar no Antigravity

```powershell
python aidw.py install --provider antigravity
```

Instala o plugin do AiDW em `~/.gemini/config/plugins/aidw/`, lido pelo app do Antigravity e pelo `agy`. A antiga
extensão do Gemini CLI (`~/.gemini/extensions/aidw/`), que o Antigravity nunca leu, deixou de ser gerada e é removida
por essa instalação. `aidw.py uninstall --provider antigravity` remove só o que o `install` acrescentou.

- Dentro do **T3 Code**, o Antigravity pode ser o chat; o trabalho delegado usa o provedor e o modelo escolhidos
  para cada função, como no Claude Code.
- Fora do T3, tudo roda nos modelos e subagentes do próprio Antigravity.
- O Antigravity só carrega os primeiros 24.000 bytes de uma skill. Por isso os sistemas, as políticas e as regras do
  contexto ficam em `skills/aidw/reference/context-rules.md`, que a skill `aidw` manda o chat ler primeiro.
- O Antigravity também lista as skills instaladas para o Codex em `~/.agents/skills/aidw-*`. A skill `aidw` do Codex
  manda um chat do Antigravity para o plugin.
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
  - **Antigravity:** `invoke_subagent` com `TypeName` = `route.subagent_type` (`aidw-<nome>`) e `Model` =
    `route.subagent_model`; o orquestrador roda `aidw.py record` sem tokens.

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
| `.aidw/contexts/<nome>/` | `install` | As regras de cada contexto, e `no-context/`: orquestrador, modos, referências, agentes, sistemas, skills |
| `.aidw/install-manifest.json` | `install` | O que o install acrescentou no Claude, Codex e Gemini (para o `uninstall` remover só isso) |
| `~/.claude/settings.json` (merge) | `install` | Regras `deny`/`ask`/`allow`, pastas liberadas e `env`, só os itens do AiDW |
| `~/.gemini/config/plugins/aidw/` | `install --provider antigravity` | Plugin do Antigravity (`plugin.json`, `mcp_config.json`, 5 agentes, skills; modos, referências e as instruções de plano e revisão dentro de `skills/aidw`) |
| `~/.codex/agents/aidw-*.toml`, `~/.agents/skills/aidw-*` | `install --provider codex` | 7 agentes base e skills — e só isso |
| `state/worktrees.json`, `state/sessions.json`, `state/t3-capabilities.json`, `<demanda>/routes.json` | comandos e hooks | Registro de worktrees, sessões no modo orquestrador, cache de capabilities T3 e decisões de roteamento |

Garantias: tudo é validado antes de gravar; sem mudança, nada é gravado; só arquivos gerados pelo AiDW são removidos; um
arquivo gerado editado à mão faz o `install` parar (a não ser com `--force`).

Um destino existente sem registro no manifesto bloqueia a instalação mesmo com conteúdo idêntico. `--force` sobrescreve arquivos alterados ou sem registro e permite que o `uninstall` os remova se permanecerem inalterados. Guarde uma cópia dos arquivos manuais antes de usar essa opção. Manifestos inválidos e links no caminho de destino bloqueiam a instalação mesmo com `--force`.
