# Comandos

Todos os comandos do AiDW: os que você digita no chat e a linha de comando `python aidw.py` (instalação, diagnóstico,
estado da demanda, worktrees, contextos e base de conhecimento).

## No chat

Tudo passa por **uma entrada**, o `/aidw` (Codex: `$aidw`), mais dois comandos próprios, que rodam em outros momentos:
`/aidw:list` e `/aidw:done`.

| Claude | Codex | O que faz |
|---|---|---|
| `/aidw <texto>` | `$aidw <texto>` | A entrada: quando a 1ª palavra é um modo (abaixo), vai direto a ele; senão, sugere o modo mais provável para o texto (id de card → `go`, "estimar" → `survey`, link de PR → `pr-review`, uma pergunta → `ask`, um erro → `investigate`…) e pergunta, com a sugestão primeiro. Sem texto, o `go` retoma a demanda desta pasta |
| `/aidw go [demanda]` | `$aidw go` | Assume o chat como orquestrador: detecta o projeto, abre ou retoma a demanda, cria o worktree e conduz o fluxo. `pr <n>` depois da demanda revisa a PR de outra pessoa. Só roda quando você chama |
| `/aidw pr-review <link ou número da PR>` | `$aidw pr-review` | Revisa a PR de outra pessoa (workflow `pr-review`): sem plano nem implementação; você escolhe o que vai para a PR. O mesmo que `/aidw go <demanda> pr <n>` |
| `/aidw survey <card ou texto>` | `$aidw survey` | Levantamento antes de implementar (workflow `survey`, só leitura): valida cada ponto do card no código, mapeia o fluxo e grava `survey-<id>.md` com horas, story points, complexidade e dúvidas ([workflow.md](workflow.md#levantamento-survey)) |
| `/aidw fix <demanda> <o quê>` | `$aidw fix` | Correção depois da entrega numa demanda que já tem código (caminho curto): `bug <n>` (um Bug que a QA devolveu), `pr` (os comentários na PR da demanda) ou o texto do ajuste; a correção, a revisão só da correção e o reteste dos passos afetados, sem plano nem Task nova |
| `/aidw ask <pergunta>` | `$aidw ask` | Uma pergunta sobre o código, um contrato ou o ambiente, fora de uma demanda: o explorador responde com `arquivo:linha` em `answer-<id>.md` (demanda `ask-<slug>`); só leitura |
| `/aidw investigate <erro, log ou registro>` | `$aidw investigate` | Investiga um problema antes de haver card: o explorador prova a causa-raiz, o `investigation-<id>.md` traz o diagnóstico e as opções e, se for defeito, o documentador redige o Bug ou a dívida técnica (demanda `inv-<slug>`); criar só com o seu OK |
| `/aidw card <ideia ou problema>` | `$aidw card` | Redige uma User Story ou uma dívida técnica com base no código (`workitem-<id>.md`, demanda `card-<slug>`); criada no board só com o seu OK dos campos |
| `/aidw kb-review [sistema, nota ou número]` | `$aidw kb-review` | Revisa a base de conhecimento contra o código: `kb check`, as notas mais antigas (ou as pedidas), cada fato confirmado ou corrigido com `arquivo:linha`; as notas só mudam com o seu OK (demanda `kb-review-<data>`) |
| `/aidw refine <card, cards ou sprint> [profundo]` | `$aidw refine` | Prepara o refinamento de demandas futuras: explica cada card em linguagem simples, confere no código o que ele pressupõe, diz se está pronto e levanta as dúvidas para produto, Tech Lead ou outro time (`refine-<card>.md`, com um índice para um lote; demanda `ref-<card ou slug>`); leve por padrão, `profundo` mapeia o fluxo; sem estimativa, só leitura |
| `/aidw explain <card(s) ou fluxo> [leve]` | `$aidw explain` | Explica uma demanda ou um fluxo — um card que você vai assumir de outra pessoa, um card para entender, como um fluxo funciona hoje: o fluxo de ponta a ponta com `arquivo:linha`, as regras de negócio, o trabalho já feito (Tasks, branch, PR), *Para assumir* e as dúvidas (`explain-<tema>.md`, demanda `exp-<card ou slug>`); só leitura |
| `/aidw exit` | `$aidw exit` | Grava a etapa e o próximo passo (`paused`) e devolve o chat ao normal |
| `/aidw diff [repo\|exit]` | — | Leva a sessão para o worktree de um repositório da demanda; o painel de diff segue ([demands-and-worktrees.md](demands-and-worktrees.md#ver-o-diff-de-cada-repositório)) |
| `/aidw knowledge [tema]` | `$aidw knowledge` | Consulta a base de conhecimento do contexto: a nota de um sistema, contrato, conceito ou demanda, com os links e quem a cita; corrige uma nota quando você pede ([contexts.md](contexts.md#base-de-conhecimento)) |
| `/aidw [modo] -<contexto> <pedido>` · `/aidw [modo] -NC <pedido>` | — | Qualquer modo, em outro contexto ou em nenhum (`-NC`), só neste chat e nesta demanda; o padrão não muda ([contexts.md](contexts.md#um-contexto-por-demanda)) |
| `/aidw context [list]` | `$aidw context` | Contextos, qual está ativo, repositório, sistemas, situação do plugin |
| `/aidw context use <nome>` | `$aidw context use <nome>` | Valida um contexto, faz dele o padrão e regenera o ambiente |
| `/aidw context create` | `$aidw context create` | Cria um contexto novo (análise dos repositórios + no mínimo 10 perguntas) |
| `/aidw providers [list \| on <nome> \| off <nome> \| assign <função> <provedor> \| model <função> <família\|auto>]` | `$aidw providers` | Lista, liga ou desliga os provedores de CLI do Claude Code (`opencode`, `codex`, `antigravity`), atribui uma função a um provedor ou escolhe a família de modelo dela, e mostra as cotas dos planos; nunca liga outro por conta própria ([Provedores no Claude Code](#provedores-no-claude-code)) |
| `/aidw <modo do contexto> …` | `$aidw <modo do contexto> …` | Um modo que o contexto do chat acrescenta: uma skill dele com `user-invocable: true` (ex.: um modo de chamado de suporte); o roteador lista junto com os outros ([skills.md](skills.md)) |
| `/aidw:list [all\|<dias>\|drop <id>…]` | `$aidw-list` | As demandas abertas de todos os contextos, cada uma com o seu (não fechadas pelo `/aidw:done` nem `dropped`), em grupos: sua vez, esperando fora do AiDW (code review, QA, UX), pausadas, paradas há mais de 14 dias; com as PRs e como retomar. Oferece fechar as abandonadas e os testes como `dropped`, só com o seu OK. Não entra no modo orquestrador |
| `/aidw:done` | `$aidw-done` | Fecha a tarefa: grava no contexto o que ela ensinou (a nota da demanda e as notas da base que ela tocou; build e ambiente no `context.toml`), valida, reinstala, faz commit e push só do repositório do contexto e marca a demanda como `done` |
| `/strip` | — | Esconde ou mostra a faixa da demanda acima do prompt (mod, [mods.md](mods.md)) |
| `/panel [aba]` | — | Abre o painel Geral, ou o painel que tem a aba pedida ([panel.md](panel.md)) |
| `/providers` | — | Abre o painel Provedores: os provedores de CLI desta máquina, os botões de ligar/desligar e as cotas dos planos ([panel.md](panel.md#provedores)) |
| `/metrics` | — | Abre o painel Métricas |
| `/review-tests` | — | Abre o painel Testes e Review (Dúvidas no levantamento); só informativo |

`/aidw`, `/aidw:list` e `/aidw:done` só rodam quando você chama, e são as únicas entradas do AiDW no menu `/` do
Claude: as skills que os modos chamam (`knowledge`, `context`, `providers`, as do contexto) e as que os agentes usam ficam ocultas
(`user-invocable: false`); o Codex mostra toda skill `$aidw-*`.

## Linha de comando (`python aidw.py …`)

Sem comando, o `aidw.py` roda o `setup`. Os comandos com `--json` imprimem a saída em JSON.

### Perfis de instalação

Use `python aidw.py install --profile claude --profile t3` para combinar fluxos. Também há `codex` e `antigravity` (instalador Gemini). Repita `--profile` no `uninstall` para remover só os perfis desejados. Use `--dry-run` para conferir a seleção. A opção legada `--provider` seleciona apenas integrações nativas e não pode ser combinada com `--profile`.

Com T3 instalado, `install` sem opções atualiza esse perfil e os nativos já instalados. O comando `uninstall` sem opções remove todos. Para um perfil T3 isolado, use `python aidw.py install --profile t3`. A mensagem gerada por `worktree t3-launch` aponta para `.aidw/t3/AGENTS.md`. Em um chat inicial aberto manualmente, peça ao chat para ler esse arquivo pelo caminho absoluto e informe o modo e a demanda.

O ambiente da sessão determina como administrar as pastas. No T3, use as ferramentas do T3 para configurar as pastas do projeto e criar worktrees na thread. O AiDW registra os worktrees com `worktree adopt`. Fora do T3, Claude Code, Codex e Antigravity mantêm seus fluxos nativos mesmo com os dois perfis instalados.

### Provedores no Claude Code

No Claude Code, o chat sempre orquestra; com o OpenCode ligado, também planeja e revisa. Os provedores de CLI extras (`opencode`, `codex`, `antigravity`) são ligados ou desligados para a máquina inteira, não por chat:

| Comando | O que faz |
|---|---|
| `providers [--usage] [--json]` | Lista o Claude e os três provedores com estado: ligado, desligado, bloqueado pelo contexto ou não instalado. Cada provedor traz `families`, `version` e `new_models` do cache de atualizações (vazios/nulo sem ele). `--usage` acrescenta as janelas do plano de cada um ligado (`5h`, `7d`, `30d`, em % usada e quando renovam); `--json` devolve os mesmos dados |
| `providers on <nome>` | Liga um provedor depois de conferir se a CLI está no PATH e se tem login; recusa sem gravar quando não está pronto ou o contexto o bloqueia |
| `providers off <nome>` | Desliga, mantendo os outros |
| `providers assign <função> <provedor>` | Escolhe quem faz cada função; um provedor de CLI é ligado junto no mesmo comando (mesma checagem de CLI e login do `on`; na falha, nada muda) |
| `providers model <função> <família\|auto> [--provider <p>]` | Escolhe a família de modelo de uma função no provedor efetivo (ou no informado); `auto` volta à regra automática. Família desconhecida é recusada listando as válidas |
| `updates [check\|run\|models\|schedule\|unschedule] [--provider <p>] [--json]` | Confere, instala ou agenda a atualização das CLIs dos provedores e atualiza as famílias de modelos |
| `workers [native\|deepseek]` | Interruptor legado para chats antigos: `deepseek` liga o `opencode` e `native` o desliga (`--usage` devolve o JSON da cota do OpenCode); Codex e Antigravity recusam `deepseek` |

Uma mudança vale para todos os chats do Claude Code da máquina já na próxima delegação: não precisa de `install` nem de chat novo, e o que já está rodando termina normalmente. O `/aidw providers` (skill) e o painel Provedores (`/providers`) fazem o mesmo; o painel não gasta tokens. O estado fica em `.aidw/providers-claude.json`; o contexto ativo pode restringir os provedores com `[execution] providers` no `context.toml` ([configuration.md](configuration.md#execution-providers-no-contexto)), e o `doctor` confere a CLI e o login de cada um ligado.

| Provedor | Quando ligado | Quando desligado |
|---|---|---|
| Claude | orquestrador (sempre ligado); com o OpenCode ligado, também planejador e revisor | — |
| OpenCode | explorer, coder, documenter, massa de testes e testes automáticos, no DeepSeek Flash High (Max depois de 2 falhas seguidas do papel na mesma entrega) | agentes nativos do Claude |
| Codex | segunda opinião do revisor em entregas de nível padrão e complexo: uma vez por entrega, na 1ª rodada, só leitura, em paralelo com a revisão; o revisor confirma cada achado antes de entrar na revisão | sem segunda opinião |
| Antigravity | pesquisa na web: o papel `researcher` roda no `agy`, só leitura | pesquisador nativo do Claude num modelo mais barato (Haiku ou Sonnet) |

Cada função escolhe o provedor com `providers assign <função> <provedor>` e a família de modelo com `providers model <função> <família|auto>`; `providers --json` lista o provedor efetivo, o `model` escolhido (`auto` quando nenhum) e as opções de cada função (sem os bloqueados pelo contexto ou não instalados). A escolha salva cai para `claude` (`none` em `second_opinion`) enquanto o provedor estiver desligado, bloqueado ou fora por `--without`, e volta a valer ao religar. A escolha guarda a família, não a versão.

| Função | Papel | Opções | Padrão |
|---|---|---|---|
| `explore` | explorer | `claude`, `opencode`, `codex`, `antigravity` | `opencode` |
| `code` | coder | `claude`, `opencode`, `codex` | `opencode` |
| `docs` | documenter | `claude`, `opencode`, `codex` | `opencode` |
| `tests` | QA com `--qa-task data\|automated` | `claude`, `opencode`, `codex` | `opencode` |
| `research` | researcher | `claude`, `antigravity` | `antigravity` |
| `second_opinion` | reviewer com `--second-opinion` | `none`, `codex`, `antigravity` | `codex` |

Sem `functions` no estado, todas as funções usam o padrão. Planner, reviewer e planejamento de QA ficam inline quando alguma de `explore`, `code`, `docs` ou `tests` roda num provedor de CLI; senão, usam agentes nativos do Claude. Codex ou Antigravity numa função de trabalho usa a matriz do papel para tier e effort; a segunda opinião no Codex e a pesquisa no Antigravity mantêm `[routing.providers.*]`, e a segunda opinião no Antigravity usa a matriz do reviewer. Uma família escolhida substitui a família do tier no provedor efetivo e o effort é limitado ao que o modelo aceita; no OpenCode o modelo escolhido começa em `high` (ou no nível suportado mais próximo) e sobe para `max` ou `xhigh` após falhas. Sem escolha, toda rota fica igual. No T3 valem as mesmas funções, provedores ligados, modelos e capabilities (`method: t3`); provedor desligado ou ausente das capabilities é recusado com o nome dele. Os hosts Codex e Antigravity usam só os próprios modelos: planner, reviewer e planejamento de QA ficam inline, papéis delegados têm teto `mid` e o coder roda `fast`/`mid`/`mid` com efforts `medium`/`high`/`xhigh` (Helium no Antigravity).

**Codex como executor:** ele só grava na worktree da entrega e na pasta da demanda (o documentador, só na demanda), o `git push` é bloqueado nas execuções dele, e o Dev e o QA exigem `--worktree`. No Windows, execuções abertas juntas passam uma de cada vez até o primeiro comando de cada uma terminar, porque o isolamento dele falha quando várias o preparam ao mesmo tempo; depois disso, rodam em paralelo.

O `route` lê o conjunto ligado em cada delegação. Falha é uma execução que termina em erro, estoura o tempo ou não traz resultado válido, ou um trabalho devolvido (`--kind fix` depois de uma execução que tinha terminado bem). Uma tarefa nova que termina bem zera a contagem; a entrega que chegou ao Max continua nele. O limite é o `[routing.workers] escalate_after` do `orchestrator/config/routing.toml` (o contexto pode trocar). As execuções ficam em `<demanda>/worker-runs.jsonl`. O `route` usa o `deepseek-v*-flash` estável mais novo do `opencode models` quando nenhuma família de modelo foi escolhida; com família escolhida, usa o modelo estável mais novo dela e, se ele não estiver disponível, para e diz o motivo e o comando para escolher outro, sem trocar de modelo. Os workers do T3 seguem a mesma subida de High para Max por entrega; quando o catálogo não oferece Max, ficam em High com aviso.

**Atualização dos provedores:** `python aidw.py updates schedule` cria a tarefa única do Windows "AiDW provider updates", a cada 4 horas, que roda `aidw.py updates run` com pythonw e sem janela (`unschedule` remove ela e a tarefa antiga do OpenCode). `updates check` só consulta, `updates run` consulta e instala, `updates models` atualiza só as famílias de modelos, `--provider <nome>` limita a um provedor e `--json` imprime só o JSON. `updates` sem ação mostra o último resultado guardado em `state/provider-updates.json`, lido pelo painel. Só são consultados os provedores com CLI no PATH. O Claude só informa que se atualiza sozinho. OpenCode e Codex atualizam pelo npm quando a versão nova é estável; com um agente ou o programa aberto a atualização espera, uma versão principal nova só é avisada, e quando a versão nova não responde a anterior volta (um Codex instalado fora do npm manda rodar `codex update`). O Antigravity não tem como saber a última versão: `updates run` guarda uma cópia do `agy`, roda `agy update`, confere `agy --version` e `agy models` e restaura a cópia se falhar. Cada checagem também atualiza as famílias de modelos e lista os modelos que apareceram nos últimos 7 dias; lista vazia mantém as anteriores e falha de rede mantém as versões anteriores.

Para uma entrega isolada, use `python aidw.py route --role coder --demand <pasta> --delivery E1 --json` e depois `python aidw.py delegate --provider opencode --agent coder --task <tarefa.md> --demand <pasta> --delivery E1 --worktree <pasta-de-trabalho>`. Para a segunda opinião, `route --role reviewer --second-opinion` e `delegate --second-opinion --provider codex --agent reviewer …`; para pesquisa, `route --role researcher` (`--provider antigravity` quando ele está ligado). A rota gravada é obrigatória. Ao trocar de ambiente, refaça a rota. O OpenCode Go recebe o contrato do papel e a tarefa e pode ler o diretório de trabalho: use dados autorizados. Cada execução tem as próprias permissões: papéis de leitura só gravam na pasta da demanda, e commit, push e o que as políticas pedem ou negam ficam bloqueados. Um comando de shell ainda pode gravar arquivos, por isso a trava de leitura continua conferindo o worktree. Fora da pasta da demanda e, para o Dev, do diretório de trabalho, as ferramentas de edição são recusadas.

**MCPs dos workers:** cada execução recebe os servidores locais que o `config/mcp.toml` libera para o papel: Context7 para todos; Playwright e Chrome DevTools para Dev e QA, sem janela e num perfil vazio (`worker_args`). Não há o que configurar no OpenCode. O board, o Figma e as telas que pedem o seu login ficam com o chat. A busca na web e as skills de orquestração são bloqueadas; sobram `database-safe` e `verify-premise`. O `disallowed_tools` do contexto e as regras `mcp__` das políticas também valem.

Ao retomar, consulte `demand show <id>`. O campo `workspace` identifica o ambiente, as pastas e a ação adequada. Os clientes nativos reutilizam as pastas existentes. O T3 reaproveita a thread e pede aprovação antes de migrar worktrees. Uma demanda encerrada não recebe adaptação.

### Instalação e diagnóstico

| Comando | O que faz |
|---|---|
| `setup [--reconfigure] [--skip-tools]` | Pré-requisitos, wizard (só sem config, ou com `--reconfigure`), pastas, instalação do plugin, registro dos MCPs e `doctor`. É o que o `setup.ps1`/`setup.sh` chamam |
| `configure [--defaults [--language <tag>]]` | Só o wizard; reescreve o `aidw.config.toml`. `--defaults` grava a configuração padrão sem perguntar |
| `install [--provider claude\|codex\|antigravity\|all] [--dry-run] [--force] [--mcp]` | Claude (padrão): os plugins `aidw` e `aidw-mods` e as regras do AiDW no `~/.claude/settings.json`; `--mcp` também registra os MCPs do catálogo no escopo do usuário. Codex: **só** os agentes e as skills `aidw-*` (`~/.agents/skills`). Antigravity: o plugin `~/.gemini/config/plugins/aidw/`. Sem `--provider`: o Claude, e o Codex/Antigravity quando já foram instalados. Um destino existente sem registro no manifesto bloqueia a instalação mesmo com conteúdo idêntico. `--force` sobrescreve arquivos alterados ou sem registro e permite que o `uninstall` os remova se permanecerem inalterados. Guarde uma cópia dos arquivos manuais antes de usar essa opção. Manifestos inválidos e links no caminho de destino bloqueiam a instalação mesmo com `--force`. |
| `uninstall [--provider claude\|codex\|gemini\|all] [--dry-run]` | Remove só o que o `install` acrescentou (padrão `all`) |
| `apply [--dry-run]` | Valida o `aidw.config.toml`, o contexto e cada prompt, e grava só o estado de execução em `.aidw/` (`runtime.json`, as definições dos agentes para o `delegate`); também remove o que o antigo modo projeto gerou na raiz. Não gera ambiente de chat: o produto é o `install`, que também o roda |
| `doctor` | Núcleo, CLIs e login, contexto (inclusive verificação de vazamento `[privacy] terms`), variáveis, MCPs, pastas, instalação, as linhas da config iguais ao padrão e o estado de execução; termina com **READY** ou **NOT READY** |
| `status [--json]` | Visão rápida, sem chamar os CLIs: contexto, roteamento por host, instalação, demandas ativas com etapa e worktree, e o que pede atenção |
| `status --agents` | Nome, nome de exibição, papel, modelo, effort e tipo de cada agente, a pasta de estado e os idiomas |
| `migrate [--apply]` | Migração única dos nomes antigos (em português, de antes do fluxo v3) para os atuais no `aidw.config.toml`, em cada contexto (`context.toml`, arquivos de workflow) e nas pastas das demandas (etapas do `demand.json`, nomes dos artefatos e as referências a eles nos próprios artefatos da demanda, a coluna Level antiga do `metrics.md`), e as sobras do Codex de instalações antigas. Por padrão só simula: mostra cada mudança; `--apply` grava. Um conflito de nomes bloqueia toda escrita até ser resolvido. Antes de alterar o `aidw.config.toml`, cria uma cópia exclusiva `before-migrate`. Idempotente |

### Dia a dia

| Comando | O que faz |
|---|---|
| `open [--provider claude\|codex] [--demand <id> [--repo <repo>] \| --path <pasta>] [--no-orchestrate] [--print] [--app]` | Abre o CLI no worktree da demanda (ou numa pasta), já chamando o orquestrador. `--print` só mostra o comando; `--app` (Codex) abre o app desktop do Codex |
| `project detect [--path <pasta>] [--json]` | Repositório, sistema do contexto e demanda de uma pasta |
| `demand set <id> [--step S] [--status active\|paused\|done\|dropped] [--title t] [--note n] [--summary s] [--pr REPO=N] [--task TICKET=ID] [--loop ID\|-] [--extra-step STEP] [--dead-end T] [--open-question T] [--answered T]` | Grava o estado da demanda (abaixo) |
| `demand show <id>` · `demand list [--active] [--stale-days N] [--all-contexts]` | Consulta o estado (inclusive `interruption`, `dead_ends` e `open_questions`); `--active` agrupa as não concluídas (sua vez, esperando fora do AiDW, pausadas, paradas há mais de N dias, padrão 14) |
| `session bind [--mode <modo>] [--request <texto>] [--demand <id>]` · `session unbind` | Põe esta sessão do Claude Code no (ou tira do) modo orquestrador e liga a demanda que ela conduz; o roteador do `/aidw` roda com o modo que escolheu (a sessão retoma nesse modo depois de uma compactação); `--session` substitui o `$CLAUDE_CODE_SESSION_ID` |
| `worktree create --repo <pasta> --demand <id> [--slug s] [--base b] [--pr n]` | Worktree da demanda, branch e junctions (idempotente); `--pr` cria o worktree só leitura da PR de outra pessoa |
| `worktree list` · `inspect <id ou pasta>` · `remove <id ou pasta>` · `cleanup [--closed] [--older-than N] [--prune-build] [--dry-run]` | Situação, remoção segura (`--repo` quando a demanda tem vários), limpeza do registro, remoção segura de demandas encerradas (`--closed`, opcionalmente `--older-than N` dias) e limpeza de pastas `bin/` e `obj/` não rastreadas/ignoradas (`--prune-build`) |
| `worktree t3-launch --demand <id> --repo <pasta> [--repo …] [--mode go\|fix\|pr-review] [--slug s] [--base b] [--base-for <repo>=<base>] [--pr n] [--project-id id]` | T3 Code: o JSON do `t3_thread_launch` que abre a demanda numa thread própria, em worktrees que o T3 cria (mesmas regras de branch e base do `create`) |
| `worktree adopt --demand <id> [--pr n] [--path pasta]` | T3 Code, na thread da demanda: registra as worktrees do T3, as junctions e o `demand.json` (idempotente); `--pr` traz a PR como alterações pendentes em `review/pr-<n>` |
| `worktree t3-migrate --demand <id> [--mode go\|fix]` | T3 Code: leva uma demanda em andamento para uma thread própria — guarda as alterações não commitadas em `state/migrations/` e libera a branch; o `adopt` as restaura |
| `t3 project` | T3 Code: garante o projeto do contexto (repositórios e pasta de demandas como `trackedFolders`) e tira do projeto atual as worktrees que um AiDW antigo adicionou |

Opções do `demand set`:

| Opção | Efeito |
|---|---|
| `--step` | Etapa atual: `UNDERSTAND`, uma ação do roteamento (`PLAN`, `REVIEW`, `TEST`, `PR`, `DONE`…), `CODE_REVIEW`/`QA_TEST` ou uma etapa de fora declarada pelo contexto |
| `--status` | `active`, `paused`, `done` ou `dropped` (abandonada ou teste: fecha sem o `/aidw:done`, então sem nota na base e sem commit; `--status active` reabre) |
| `--title`, `--note` | Título do card; onde parou / próximo passo (o painel mostra a nota) |
| `--summary` | Do que se trata a demanda, até 4 linhas (o mapa da demanda no painel) |
| `--pr REPO=N` | A PR aberta de um dos repositórios da demanda (repetível) |
| `--task TICKET=ID` | O work item criado para uma entrega, ex.: `E1=5001` (repetível) |
| `--loop ID` | Um laço de correção depois da entrega (ex.: `bug-1234`): as rodadas de revisão dele contam a partir de 1; `-` limpa |
| `--extra-step STEP` | Uma etapa de fora do contexto pela qual a demanda passa (repetível; `-STEP` tira) |
| `--dead-end TEXT` | Caminho descartado e por quê (repetível; até 300 caracteres; guarda os 20 mais recentes; repetido não duplica) |
| `--open-question TEXT` | Dúvida em aberto para depois (repetível; até 300 caracteres; guarda as 20 mais recentes; repetido não duplica) |
| `--answered TEXT` | Fecha a dúvida aberta com esse texto ou a única que começa assim; nenhuma ou várias: erro com a lista das abertas |

### Contextos

| Comando | O que faz |
|---|---|
| `context list` | Lista os contextos |
| `context check [<nome>] [--no-fetch]` | Valida um contexto como se estivesse ativo (padrão: o ativo): build completo, repositório Git próprio, ignorado pelo AiDW, pasta de estado exclusiva, trava `[privacy] terms`, base de conhecimento, upstreams (com fetch antes, a não ser com `--no-fetch`) |
| `context check --upstream [--no-fetch]` | Só os upstreams do contexto ativo: faz o fetch e avisa quando as cópias (`synced`) ou o checkout local ficaram atrás do remoto; em silêncio quando estão em dia; roda no início de todo workflow |
| `<comando> --context <nome\|nc>` | Roda `worktree`, `demand`, `session`, `kb`, `project`, `route`, `guard`, `delegate`, `record`, `status` ou `open` nesse contexto. Sem ele: o da demanda, depois o da sessão e por último o padrão |
| `session rules [--role <papel>] [--request <texto>]` | Os arquivos de regras do contexto desta sessão |
| `context use [<nome>] [--skip-install]` | Ativa (nome vazio = nenhum) e, se instalado, atualiza o plugin |
| `context create <nome> [--description d] [--mcp a,b] [--env A,B] [--language <tag>]` | Cria `contexts/<nome>/` com a estrutura mínima e repositório Git próprio |

### Base de conhecimento

| Comando | O que faz |
|---|---|
| `kb show <sistema\|nota> [--brief] [--json]` | Uma nota, os links dela e quem a cita (chave do sistema, nome, alias ou título). `--brief`: só a nota |
| `kb search <palavras> [--limit n] [--json]` | Notas com todas as palavras, sem acento nem caixa; título e palavras-chave pesam mais. Sem nenhuma com todas as palavras (e com 2+ palavras), devolve as parciais com mais palavras, marcadas e com as que faltaram |
| `kb stamp <nota> <repo:caminho>… [--json]` | Grava no frontmatter `codigo: ["Repo:caminho#hash"]` com o hash do conteúdo na branch base (`base` do sistema no `context.toml`), para os 1 a 5 arquivos que sustentam o fato; o hash nunca é escrito à mão. Nota, repositório ou arquivo inexistente (ou ainda sem merge na base) é erro sem gravar |
| `kb stale [--json]` | Notas com `codigo` que não estão em dia, com a referência e o motivo (`changed`, `missing`, `unmerged`); `unknown` num grupo à parte, que não é problema; termina com 0 e diz quantas notas têm `codigo` e quantas não |
| `kb affected --demand <id> [--json]` | Notas que citam arquivos alterados pela demanda: lê o diff do worktree (ou `<base>...<branch>` sem worktree; sem os dois, aviso sem falhar) e mostra as notas e os arquivos que as ligam |
| `kb check [--json]` | Links quebrados, nomes repetidos, frontmatter, sistemas inexistentes, sistema sem nota, órfãs, texto com cara de segredo; nota com `codigo` válido não recebe o aviso dos 180 dias e `codigo` malformado é erro; avisa nota com mais de 150 linhas ou sem conferência há 6 meses (também roda no `context check`) |
| `kb index` | Regenera o `index.md`: as notas por tipo e o glossário dos conceitos |
| `kb collect <demanda> [--json]` | Junta o que a demanda aprendeu (as seções *Knowledge base* dos relatórios, o `learnings-<id>.md`, as notas do resumo, as decisões do plano, as dúvidas respondidas do levantamento, do refinamento ou do entendimento) no `collect-<id>.md`, para o `/aidw:done`. Mascara segredos reconhecíveis (senha, token, CPF…) e informa quantos por arquivo; é ajuda, não garantia |

### Roteamento, modelos e host

| Comando | O que faz |
|---|---|
| `models [--capabilities <arquivo>] [--json]` | Mostra a régua de famílias (`config/models.toml`), os modelos mais novos resolvidos por provedor (`claude`, `codex`, `gemini`), famílias só de chat (`fable`, `astra`) e avisos de famílias desconhecidas |
| `route --role <r> [--demand <d>] [--delivery E1] [--round N] [--kind k] [--signal s] [--raise-to lvl --reason r] [--dev-provider p] [--host h] [--chat-provider p] [--capabilities f] [--no-save] [--json]` | Resolve nível de complexidade, tier, effort, provedor, modelo e método (`native` \| `t3` \| `inline`) antes de delegar e grava `<demanda>/routes.json`; decisões de uma família escolhida trazem `chosen_model: true` |
| `route --session [--json]` | Mostra a tabela de roteamento da sessão atual para os 6 papéis delegados |
| `route --report [--json]` | Relatório de calibração entre demandas: nível × provedor × delegações × achados mantidos/descartados × custo (preços de API conferidos em 26/12/2026) |
| `host [--json]` | Detecta o host atual (`t3-code`, `claude-code`, `codex`, `gemini`) e o provedor do chat |
| `guard snapshot\|check --worktree <pasta> --demand <d> [--label x] [--json]` | Tira o retrato do worktree antes de um agente só-leitura de outro provedor e verifica se algo mudou (`state: "agent_wrote"` se modificou) |

### Usados pelo orquestrador

| Comando | O que faz |
|---|---|
| `record --agent <nome> [--effort e] --label <x> --demand <pasta> [--state s] [--provider p] [--host h] [--t3-task id] [--model m] [--executed-model id] [--executed-effort e] [--level l] [--signals s] [--delivery E1] [--tokens N --tool-uses N --duration-ms N \| --codex-task <t>]` | Registra uma delegação no `metrics.md` (com `Level` e `Signals`) e imprime o cabeçalho e o resumo. Cada chamada acrescenta uma linha a `executions.jsonl` na pasta da demanda; com entrega (por `--delivery`, pelo label ou pela rota ativa) acrescenta também a execução a `delivery-usage.jsonl`. O campo `execution` do JSON compara pedido e evidência para modelo e esforço separadamente (`match`, `mismatch`, `unknown`). No T3, informe `executedModel` após a conclusão. Omita dados sem confirmação. As opções do pedido sozinhas não comprovam o esforço. |
| `record --orchestrator --demand <pasta> --session <id> [--model m] [--step S] …` | Soma um turno do chat principal no `orchestrator-metrics.md` |
| `record --accepted --delivery <E1> --demand <pasta>` | Marca a entrega aceita (de novo depois de uma correção posterior atualiza a linha) e grava `delivery-metrics.md`: uma linha por entrega aceita (as partes de uma dividida, `E1-P1`, contam para a `E1`) com execuções, correções, falhas, tempo dos agentes, tokens, custo e execuções sem preço. O custo do chat, de `orchestrator-metrics.md`, aparece abaixo, sem ser dividido por entrega. Dá erro sem gravar quando a entrega não tem execuções registradas |
| `delegate [--provider claude\|codex\|opencode\|antigravity] --agent <a> --task <arquivo> --demand <pasta> [--worktree <pasta>] [--effort e] [--model m] [--label x] [--second-opinion] [--max-turns n] [--timeout s]` | Executor entre provedores fora do T3 Code: roda o adaptador do provedor com `guard` automático de só leitura quando `--worktree` é passado. `AIDW_DEBUG=1` grava um log de depuração na demanda |

## Scripts e testes

```powershell
.\setup.ps1                         # ./setup.sh no Linux/macOS
.\doctor.ps1                        # ./doctor.sh no Linux/macOS
python tests/run.py                  # suíte completa
python tests/run.py --suite unit     # testes unitários puros
python tests/run.py --suite integration -j 4
python tests/run.py --suite integration -j 4 --profile
python tests/run.py --suite integration -j 4 --serialize-clones
python tests/run.py --suite architecture
python tests/run.py WorktreeTest.test_worktree_cycle
claude plugin validate mods/aidw-mods    # valida o plugin de mods no Claude Code
claude plugin test mods/aidw-mods        # roda os testes dos mods (separados do tests/run.py)
python -m unittest discover -s tests
python tests/test_apply.py --update  # atualiza referências golden para uma mudança intencional
```

O runner aceita filtros por classe, método e nome qualificado. A opção `-j` controla os processos paralelos. Os testes unitários rodam no processo do runner com controles de I/O externo. Os de integração e arquitetura rodam em processos separados. Uma seleção sem testes falha.

O CI (`.github/workflows/tests.yml`) roda a suíte inteira em Ubuntu, Windows e macOS (Python 3.13; Ubuntu também com 3.11) a cada push na `main` e a cada pull request, com `python tests/run.py -j 4`, sem segredo e com 30 minutos de limite.

`--profile` mostra os tempos por operação, os dez casos isolados mais lentos e o tempo ocioso dos processos no fim da fila. Os tempos se sobrepõem. Por exemplo, o tempo da CLI inclui as chamadas ao Git feitas pelo `subprocess.run` do Python. Compare a duração das execuções com o perfil desligado.

No Windows, experimente `--serialize-clones` se o Git apresentar erros intermitentes de `sh.exe` com `add_item`. A opção permite apenas um teste com clone local por vez na mesma execução. Os demais testes podem ocupar as vagas restantes. A restrição vale pelo teste inteiro, o que pode aumentar o tempo ao selecionar apenas casos com clone. As falhas continuam visíveis, sem novas tentativas automáticas.

`aidw.py` continua como entrada pública e preserva as exportações de compatibilidade; execute-o diretamente ou use `python -m aidw` na raiz do repositório. `aidw_guard.py` continua como hook independente. O pacote interno `aidw_core/` está organizado assim:

- `cli/`: composição da entrada, despacho, status e comandos de guarda.
- `config/`: configurações, padrões, caminhos e contextos. `config/paths.py` calcula a raiz do repositório pela própria localização, independentemente da pasta atual.
  Use `base.py` para padrões e validação da execução, `store.py` para persistência, `serialization.py` para gerar TOML, `context_data.py` para dados do contexto, `catalog.py` para descoberta de modelos e `agents.py` para resolução dos agentes. A aplicação e a validação das regras de roteamento ficam em `routing/config.py`. As importações anteriores por `config/settings.py` continuam disponíveis.
- `routing/`: modelos, regras, política, estado e comandos de roteamento.
- `workspace/`: demandas, registro, worktrees, Git e T3.
  `worktrees.py` trata os comandos, a detecção de projeto e o hook de criação. Os módulos `worktree_*` separam organização de pastas e links, criação e remoção, limpeza, abertura no T3, backup e restauração, migração e adoção. Importe cada função do módulo responsável. As importações anteriores por `worktrees.py` e `aidw.py` continuam disponíveis.
- `execution/`: adaptadores de provedores e métricas.
- `installation/`: instalação, renderização, setup, doctor e migração.
  Cada provedor tem um módulo de instalação, remoção e verificação em `install_claude.py`, `install_codex.py` ou `install_gemini.py`. Os três compartilham `install_manifest.py`. As importações anteriores continuam disponíveis por `install.py`.
  `render.py` coordena a geração em memória e a atualização do ambiente de execução. Os módulos `render_*` cuidam de seções comuns, MCP, agentes, delegação, orquestração, skills e arquivos gerados. Concentre as alterações em disco em `render_runtime.py` e importe novas funções diretamente dos módulos responsáveis.
- `knowledge/`: notas, comandos e Markdown da base de conhecimento.
- `infra/`: auxiliares de arquivos, processos, perguntas, guarda e relatórios.

Coloque testes puros em memória em `tests/unit/<domínio>/`; testes de CLI, persistência, Git e hooks em `tests/integration/`; e verificações de dependências e compatibilidade em `tests/architecture/`. Auxiliares compartilhados de integração ficam em `tests/support/`; `tests/fixtures/` e `tests/golden/` guardam dados e referências. Módulos de domínio não devem importar a entrada pública, e os imports devem permanecer acíclicos.
