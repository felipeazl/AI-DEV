# AiDW

[English](README.md)

**AiDW** (AI Development Workflow) é um fluxo de **desenvolvimento agêntico multi-provedor** para **T3 Code**,
**Claude Code**, **Codex**, **Gemini CLI** e **Antigravity**: um workflow, um time de agentes e um conjunto de skills.
Você conversa com **um único chat**, o **orquestrador**, como conversaria com um tech lead. Ele entende o pedido, manda
um agente barato ler o código, encomenda um plano curto e autossuficiente, leva o plano à sua aprovação, delega o código,
a revisão e os testes, e te chama nos pontos que são seus: o plano, os achados da revisão, a sua revisão de código, os
passos manuais do teste e o OK da PR.

```text
 Você ─► /aidw go 1234
            │
            ▼
      orquestrador ── entende ─► explorer lê o código ─► planner escreve o plano ─► você aprova
            │
            ▼
      coder implementa (worktree isolado)  ‖  documenter cria as Tasks  ‖  qa monta o roteiro e a massa
            │
            ▼
      reviewer (qualidade, bugs, segurança) ─► você decide os achados ─► coder corrige ⇄ reviewer
            │
            ▼
      sua revisão de código ─► qa testa (API, navegador) + você os passos manuais ─► PR com um OK ─► pronto
```

> **Multi-provedor desde o núcleo.** Roda no **T3 Code** (roteamento entre provedores com `delegate_task` e painel de
> diff por thread da demanda), no **Claude Code** (plugin `aidw` com hooks, regras de permissão, `/aidw diff` e
> provedores de CLI opcionais OpenCode, Codex e Antigravity), no
> **Codex CLI** (`install --provider codex`, agentes e skills em `~/.agents/skills/aidw-*` — descobertas também pelo
> **Antigravity**) e no **Gemini CLI** (extensão `install --provider gemini`). Fora do T3 Code, `aidw.py delegate
> --provider` faz a ponte entre provedores. Veja [docs/pt-BR/claude-and-codex.md](docs/pt-BR/claude-and-codex.md).

## Por que usar

| Sem AiDW | Com AiDW |
|---|---|
| Um chat faz tudo. | No CLI nativo, os agentes usam o provedor do chat; no Claude Code dá para ligar OpenCode, Codex e Antigravity nos papéis deles; no T3, planner e reviewer atuam no chat e os demais usam DeepSeek Flash High (OpenCode Go). |
| O mesmo modelo caro para ler arquivo e para decidir arquitetura. | **Modelo, effort e provedor por delegação**: o `aidw.py route` escolhe tier e effort pelos sinais de complexidade de cada entrega e pela política do host. |
| Você revisa sozinho o que o modelo escreveu. | O **reviewer** cobre qualidade, bugs e segurança; você decide cada achado. No T3, a revisão ocorre no chat. |
| Regras do time repetidas a cada prompt. | Um **contexto** guarda sistemas, comandos de build, convenções e políticas; todo agente já recebe. |
| O modelo decide o que é seguro. | **O modelo nunca é a última barreira**: permissões do CLI, hooks e validadores bloqueiam o que é de risco. |
| Fechou o chat, perdeu o fio. | Cada demanda tem pasta, estado e métricas: dá para **retomar** de onde parou e ver quanto cada etapa custou. |

## Sumário

1. [Instalação](#1-instalação)
2. [Como usar](#2-como-usar)
3. [O que vem incluído](#3-o-que-vem-incluído)
4. [Configuração](#4-configuração)
5. [Segurança](#5-segurança)
6. [Documentação](#6-documentação)

## 1. Instalação

### Pré-requisitos

| Ferramenta | Para quê | Instalação (Windows) |
|---|---|---|
| **Python 3.11+** | o `aidw.py` (só biblioteca padrão, nada de `pip install`) | `winget install Python.Python.3.13` (o `setup.ps1` oferece) |
| **Git** | repositórios, worktrees e o próprio AiDW | `winget install Git.Git` |
| **Node.js LTS** | servidores MCP locais via `npx` | `winget install OpenJS.NodeJS.LTS` |
| **Claude Code** | orquestrador, subagentes nativos, hooks, mods, `/aidw diff` e regras de permissão | `irm https://claude.ai/install.ps1 \| iex` |
| **T3 Code** (opcional) | app multi-provedor (Claude, Codex, Gemini/Antigravity) com thread e painel de diff por demanda | — |
| **Gemini CLI / Antigravity** (opcional) | provedor de CLI no Claude Code (pesquisa na web) ou skills via `~/.agents/skills`; extensão do Gemini CLI | provedor: a CLI do Antigravity (`agy`), com login; extensão: `npm i -g @google/gemini-cli` |
| **Codex CLI** (opcional) | provedor independente, segunda opinião no Claude Code, agentes (`~/.codex/agents`) e skills (`~/.agents/skills`) | `npm i -g @openai/codex` |

Não é preciso API key: tudo roda com o login do CLI (assinatura do Claude, OpenCode, Google/Antigravity ou conta do ChatGPT).

### Passo a passo

Faça login no Claude Code uma vez antes do setup (rode `claude` e autentique). Depois:

```powershell
git clone https://github.com/felipeazl/AI-DEV.git C:\AiDW
cd C:\AiDW
git clone <url do seu contexto> contexts\<nome>    # opcional: as regras do seu time (docs/pt-BR/contexts.md)
.\setup.ps1                                       # Linux/macOS: ./setup.sh
python aidw.py install                            # o /aidw passa a existir em qualquer pasta
.\doctor.ps1                                      # confirma tudo e termina com READY ou NOT READY
```

| Etapa | O que faz |
|---|---|
| `setup` | Garante o Python, roda o **wizard** e grava o `aidw.config.toml`. Confere Git, Node, os CLIs e o login (oferece instalar o que falta), cria as pastas que faltam, instala o plugin, oferece registrar os MCPs do contexto e termina com o `doctor`. |
| `install` | Gera o plugin **`aidw`** (7 agentes base, skills, comandos, hooks) e o plugin **`aidw-mods`** ([mods](docs/pt-BR/mods.md)) e instala os dois no Claude Code (CLI e app desktop). Acrescenta ao `~/.claude/settings.json` só as regras do AiDW. Também atualiza Codex e Gemini se já tiverem sido instalados (ou com `--provider gemini\|codex\|all`). |
| `install --provider codex \| gemini` | Opcional. Instala os agentes e skills `aidw-*` para Codex e Antigravity (`~/.codex/agents`, `~/.agents/skills`) ou a extensão no Gemini CLI (`~/.gemini/extensions/aidw/`). |
| `doctor` | Verifica núcleo, CLIs, login, os provedores de CLI ligados, contexto, variáveis de ambiente, MCPs, pastas e instalação. Não altera nada. |
| `providers [on\|off <nome>]` | Opcional. Liga ou desliga OpenCode, Codex ou Antigravity no Claude Code para esta máquina (confere a CLI e o login); `providers --usage` mostra as cotas dos planos ligados. |

**O wizard**, na primeira instalação, oferece a **configuração recomendada** (Claude Code, os modelos e agentes
padrão): responda `y` e ele só pergunta quatro coisas:

1. **As pastas dos seus projetos** — a(s) pasta(s) onde ficam seus repositórios Git, ex.: `C:/Repos`.
2. **MCPs** — Enter mantém todos (navegador, Chrome DevTools, Figma, documentação de bibliotecas).
3. **Idioma** da conversa.
4. **Contexto** — as regras do seu time. O time já tem um: clone em `contexts/<nome>/` antes do setup. Ainda não tem:
   escolha *none*; depois, num chat do Claude Code, o `/aidw context create` lê seus repositórios, te pergunta sobre
   eles e monta um ([docs/pt-BR/contexts.md](docs/pt-BR/contexts.md#criar-um-contexto)).

Tudo pode ser mudado depois com `python aidw.py configure` (o wizard completo: modelo e effort de cada agente, agentes
a desligar, nomes).

Depois do `install`, **abra um chat novo**: o `/aidw` aparece em qualquer pasta. Um primeiro teste barato e que
não altera nada, numa pasta de repositório: `/aidw ask como X está implementado?`.

- **Atualizar:** `git pull` no AiDW (e no contexto), depois `python aidw.py install` e um chat novo.
- **Outra máquina:** clone o AiDW e o contexto, rode `setup` e `install`. O `aidw.config.toml` e os arquivos gerados
  não são versionados; o `aidw.config.example.toml` é o modelo.
- **Desinstalar:** `python aidw.py uninstall` remove só o que o `install` acrescentou.

## 2. Como usar

Abra um chat do Claude Code, de preferência na pasta do repositório, e chame o `/aidw` com o que você quer. Quando a 1ª
palavra é um modo, vai direto a ele; senão, o AiDW sugere o modo pelo texto e pergunta, com a sugestão primeiro:

```text
/aidw 1234                    ← id ou link do card: sugere o go (implementar); uma descrição do que fazer também serve
/aidw go 1234                 ← direto no modo: go
/aidw go                      ← sem argumento: retoma a demanda desta pasta
/aidw pr-review 5678          ← revisa a PR de outra pessoa (sem implementar)
/aidw survey 1234             ← levantamento: valida o card no código e estima (sem implementar)
/aidw fix us-1234 bug 5678    ← bug devolvido pelo QA: o caminho curto na demanda
/aidw como funciona X?        ← uma pergunta: sugere o ask, respondida com arquivo:linha
/aidw investigate <erro>      ← causa-raiz de um problema e, se for defeito, o Bug redigido
/aidw refine 1234 1235        ← prepara o refinamento: cada card explicado, pronto ou não, e as dúvidas
/aidw explain 1234            ← explica uma demanda (ou um fluxo) de ponta a ponta, para entender ou assumir
```

O orquestrador detecta o projeto, abre a demanda (ou **retoma da etapa gravada**), cria o worktree, leva o chat para
ele e conduz o fluxo até a PR. Ele segue sozinho entre os seus pontos fixos (plano, achados da revisão, sua revisão de
código, passos manuais, PR), as ações travadas, as dúvidas reais e o que sair do plano.

### Comandos do chat

| Claude | Codex | O que faz |
|---|---|---|
| `/aidw <modo ou texto>` | `$aidw <modo ou texto>` | A entrada única. Modos: `go`, `fix`, `survey`, `pr-review`, `ask`, `investigate`, `card`, `kb-review`, `refine`, `explain`, `exit`, `diff` (Claude), `knowledge`, `context`, `providers` e os que o contexto ativo acrescenta |
| `/aidw:list` | `$aidw-list` | Lista as demandas abertas, em grupos por de quem é a vez |
| `/aidw:done` | `$aidw-done` | Fecha a tarefa: grava no contexto o que ela ensinou e faz commit do contexto |
| `/strip` · `/panel [aba]` · `/metrics` · `/review-tests` | — | Mods: esconder/mostrar a faixa da demanda; abrir os painéis Geral, Métricas e Testes e Review |
| `/providers` | — | Mods: abre o painel Provedores, com os provedores de CLI desta máquina, os botões de ligar/desligar e as cotas dos planos |

O que cada modo faz, e todos os comandos e opções: [docs/pt-BR/commands.md](docs/pt-BR/commands.md).

### Conversar com o orquestrador

| Você quer | Diga |
|---|---|
| Saber onde está | "Em que etapa estamos?" |
| Outro modelo numa tarefa | "Use Opus no coder neste ticket" |
| Menos custo | "Essa correção é pequena, use o coder medium" |
| Ver o diff de outro repositório | "Mostra o diff do front" |
| Só uma resposta, sem fluxo | "Só me responda, sem delegar" |

Cada resultado de agente aparece com o cabeçalho e o resumo **medidos** (nunca estimados):

```text
## Coder - claude-sonnet High
Coder (e1-r1) | Claude Sonnet | effort high | 67,448 tokens | 156 s
```

### Onde as coisas ficam

- **Worktrees:** `<raiz dos worktrees>/<demanda>/<repo>` (padrão `C:/wt` no Windows, `~/wt` nos outros), um por
  repositório, cada um na sua branch. O seu working copy nunca é tocado.
- **Artefatos:** `<pasta de estado>/<demanda>/` — resumo do card, exploração, plano, diffs, revisões, as suas decisões,
  o roteiro de testes, o texto da PR, `metrics.md` e `demand.json` (o estado para retomar).

## 3. O que vem incluído

### Workflows

| Workflow | Para | Arquivo |
|---|---|---|
| `development` | Feature, melhoria, bug, dívida técnica ou correção urgente, do card até a PR | `workflows/development.yaml` |
| `pr-review` | Revisar a PR de outra pessoa; quem corrige é o autor, você escolhe o que é publicado | `workflows/pr-review.yaml` |
| `survey` | Levantamento: estimar uma demanda antes de alguém implementar; só leitura | `workflows/survey.yaml` |

Etapa por etapa: [docs/pt-BR/workflow.md](docs/pt-BR/workflow.md).

### Agentes e roteamento por delegação

O AiDW define **6 agentes delegados** (`explorer`, `planner`, `coder`, `reviewer`, `qa`, `documenter`) além do
`orchestrator` (o chat principal):

| Agente | Faz | Leve / Padrão | Complexa |
|---|---|---|---|
| `orchestrator` | O chat principal: conduz, lê o plano, delega, leva as decisões a você, abre a PR com o seu OK | modelo e effort do chat | — |
| `explorer` | Lê código e ambiente e responde perguntas numeradas com `arquivo:linha` | `fast` (Haiku / Hydrogen) · `medium` | `mid` · `high` |
| `planner` | Escreve o plano (bloco `Complexity:` por entrega); ajusta quando você pede | `mid` (Sonnet / Neon) · `high` (**piso**) | `top` · `high` |
| `coder` | Implementa uma entrega por vez: código, testes, build | `mid` · `medium` (leve) / `high` (padrão) | `top` · `medium` |
| `reviewer` | Revisa o diff contra o plano (qualidade, bugs, segurança); rodada de fix → `mid` `low`/`medium` | `mid` (Gemini Neon ou Claude Sonnet) · `high` (**piso** r1) | `top` · `high` |
| `qa` | Roteiro e massa em paralelo com o código; depois roda os testes automáticos | `mid` · `medium` | `mid` · `high` |
| `documenter` | README da demanda, Tasks no board e o texto da PR | `fast` (Gemini Hydrogen ou Claude Haiku) · `medium` | `fast` · `medium` |

- Antes de cada delegação, o `aidw.py route` combina os sinais do bloco `Complexity:` (`files`, `systems`, `signals`
  no `plan-<id>.md`), a `[routing.matrix]` (`orchestrator/config/routing.toml`), a política do host
  (`native`, `work`, `personal`, `custom`) e a **régua de famílias** (`config/models.toml`, resolvida para a versão
  mais nova disponível via `aidw.py models`).
Como o roteamento, a régua de modelos e as sobreposições funcionam: [docs/pt-BR/agents.md](docs/pt-BR/agents.md#modelos-e-roteamento).

No T3 Code, o chat define os critérios de QA, planeja os testes e conduz os passos manuais com você, coletando evidências. `--role qa` usa `--qa-task plan` por padrão; `plan` e `manual` ficam no chat. DeepSeek Flash High (OpenCode Go) só busca massas autorizadas (`--qa-task data`) e executa verificações automáticas de backend/web (`--qa-task automated`).

No Claude Code, o chat sempre orquestra. Com o OpenCode ligado (via `/aidw providers` ou o painel Provedores), ele também planeja e revisa, e o OpenCode roda exploração, código, documentação e testes automáticos; o Codex dá a segunda opinião do revisor em entregas de nível padrão e complexo, e o Antigravity faz a pesquisa na web. Com o OpenCode desligado, plano, revisão e os demais papéis ficam com os agentes nativos do Claude.

### Skills

`to-spec` (planner), `code-review` (reviewer), `verify-premise`, `prepare-worktree`, `database-safe`, além dos modos e
comandos `go`, `survey`, `fix`, `pr-review`, `ask`, `investigate`, `card`, `kb-review`, `refine`, `explain`, `exit`,
`diff`, `done`, `knowledge`, `context`, `providers`. Veja [docs/pt-BR/skills.md](docs/pt-BR/skills.md).

### Contextos

O AiDW é **independente de contexto**. Um **contexto** é o pacote de regras de um time, num repositório Git privado em
`contexts/<nome>/`: sistemas e os comandos de build e teste, regras por agente, políticas, permissões, MCPs, skills,
validadores e uma base de conhecimento. Sem contexto, o AiDW roda com as regras genéricas. Veja
[docs/pt-BR/contexts.md](docs/pt-BR/contexts.md).

## 4. Configuração

Três camadas, cada uma sobre a anterior:

| Camada | Onde | Versionado | Quem muda |
|---|---|---|---|
| **Núcleo** | este repositório: agentes, skills, fluxo, roteamento, catálogo de modelos, políticas genéricas | sim | quem mantém o AiDW |
| **Contexto** | `contexts/<nome>/`: sistemas, regras do time, permissões, MCPs | sim (repo do time) | o time |
| **Máquina** | `aidw.config.toml`: o seu perfil | não | você |

```toml
[ui]
language = "pt-BR"                  # idioma do chat (BCP-47: "en", "pt-BR"…); padrão "en"

[workspace]
project_dirs = ["C:/Repos"]         # onde ficam os seus repositórios



[agents.coder]                      # nome de exibição opcional
name = "Dev"
```

O contexto ativo fica em `state/config.json` via `python aidw.py context use <nome>` (fora do `aidw.config.toml`).
`python aidw.py configure` refaz pelo wizard; ou edite à mão, rode `python aidw.py install` e abra um chat novo. Campo a
campo, idioma e perfis de execução: [docs/pt-BR/configuration.md](docs/pt-BR/configuration.md).

## 5. Segurança

**O modelo nunca é a última barreira.** No Claude Code:

- **Regras do CLI:** force push, `reset --hard`, `clean -f` e leitura de `.env` são bloqueados sempre; o que o contexto
  ou a sua configuração marcam como `ask` (commit, push, SQL de escrita…) sempre pede o seu OK.
- **Worktree e guard:** os agentes trabalham no worktree; hooks impedem agentes nativos de editar o working copy
  principal, o `aidw.py guard` verifica agentes só-leitura de outros provedores (`state: "agent_wrote"` pede aprovação)
  e commit com ajuste de teste esquecido é recusado.
- **Trava de privacidade:** o contexto pode declarar `[privacy] terms` no `context.toml`; o `doctor`, o `context check` e
  os testes falham se algum termo sensível aparecer em arquivo versionado do AiDW.
- **Escopo por agente:** cada papel tem só as ferramentas e os MCPs que precisa.
- **Validadores do contexto:** operações de risco passam por scripts que recusam o que não é permitido.
- **Ação travada vira proposta:** o agente devolve o comando exato, o orquestrador pede o seu OK uma vez.
- **Provedores de CLI:** o OpenCode edita só a pasta da demanda (e o diretório de trabalho do Dev) e bloqueia commit, push e o que as políticas negam; a segunda opinião do Codex roda no sandbox só-leitura; o Antigravity nega escrita e terminal. As cotas não trazem dados da conta.

No Codex como host, o AiDW não instala nada disso: valem só as aprovações do próprio Codex. Detalhes:
[docs/pt-BR/security.md](docs/pt-BR/security.md).

## 6. Documentação

| Documento | Conteúdo |
|---|---|
| [workflow.md](docs/pt-BR/workflow.md) | O fluxo etapa por etapa, onde você decide, estados, revisão, testes, PR, revisão de PR, levantamento, artefatos |
| [agents.md](docs/pt-BR/agents.md) | Cada agente, matriz de roteamento, níveis de complexidade, régua de modelos, contrato de saída, criar um agente |
| [configuration.md](docs/pt-BR/configuration.md) | `aidw.config.toml` campo a campo, idioma, perfis de execução, arquivos de configuração do núcleo |
| [commands.md](docs/pt-BR/commands.md) | Todos os comandos do chat e do `aidw.py` |
| [contexts.md](docs/pt-BR/contexts.md) | Estrutura de um contexto, `context.toml`, políticas, base de conhecimento, `[privacy]`, criar um |
| [demands-and-worktrees.md](docs/pt-BR/demands-and-worktrees.md) | Pasta da demanda, worktrees, vários repositórios, `/aidw diff`, retomar e limpar |
| [skills.md](docs/pt-BR/skills.md) | Cada skill, `skills` × `preload`, skills do contexto, escrever uma |
| [security.md](docs/pt-BR/security.md) | As camadas de proteção, guard entre provedores, trava de privacidade e políticas do núcleo |
| [mods.md](docs/pt-BR/mods.md) | Os mods do Claude Code (`aidw-mods`): faixa, métricas, travas da delegação pelo `routes.json`, filtro de segredos |
| [panel.md](docs/pt-BR/panel.md) | O que cada painel mostra e de onde vem cada dado |
| [claude-and-codex.md](docs/pt-BR/claude-and-codex.md) | T3 Code, Claude Code, Codex CLI, Gemini CLI, Antigravity, execução entre provedores e arquivos gerados |
| [troubleshooting.md](docs/pt-BR/troubleshooting.md) | Sintomas comuns e como resolver |

## Desenvolvimento e testes

A entrada pública é `aidw.py`; os módulos de implementação ficam em `aidw_core/`, e `aidw_guard.py` continua como hook independente. Os caminhos partem da raiz do repositório, independentemente da pasta atual. Veja [scripts, mapa dos pacotes e comandos de teste](docs/pt-BR/commands.md#scripts-e-testes) para selecionar suítes e saber onde adicionar testes.
