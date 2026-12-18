# Agentes

Um agente é um **papel** com uma definição (`agents/<papel>/AGENT.md`), ferramentas e skills. O orquestrador é o chat
principal; os outros são **7 agentes delegados base** (`explorer`, `researcher`, `planner`, `coder`, `reviewer`, `qa`,
`documenter`),
executados como subagente nativo do provedor do chat (`Agent` no Claude, `spawn_agent` no Codex, subagente no Gemini) ou
entre provedores pelo T3 Code (`delegate_task`) ou `aidw.py delegate --provider`. Não há cópias de variantes.

São oito papéis ao todo: orchestrator, explorer, researcher, planner, coder, reviewer, qa e documenter.

## Papel e nome

O **papel** é fixo e é o que o AiDW usa internamente (`coder`, `reviewer`…). O **nome** é o que aparece para você e
pode ser trocado no `aidw.config.toml` (por padrão é igual ao papel). No Claude Code os 7 agentes se chamam
`aidw:<nome>`; no Codex, `aidw-<nome>`; no Gemini CLI, `aidw-<nome>`.

| Papel | Ferramentas | Escreve código? |
|---|---|---|
| `orchestrator` | as do chat | não (só quando você pede, ou na manutenção do próprio AiDW) |
| `explorer` | leitura, shell (SELECT pelo validador do contexto), grava o relatório | não |
| `researcher` | leitura, busca/leitura web (`WebSearch`, `WebFetch`), `Context7`, grava o relatório | não |
| `planner` | leitura, shell, grava o plano | não |
| `coder` | leitura, edição, shell | **sim**, só no worktree |
| `reviewer` | leitura, shell, grava a revisão | não |
| `qa` | leitura, shell, navegador (Playwright, Chrome DevTools; Claude in Chrome de reserva), grava o roteiro e o relatório | não (pede ajustes ao coder) |
| `documenter` | leitura, edição, shell, board | só texto (Tasks, PR) |

Cada papel recebe também os servidores MCP que o `config/mcp.toml` libera para ele, menos as ferramentas que o contexto
bloqueia para ele (`disallowed_tools`).

## O que cada um faz

**Orchestrator** — conduz a demanda de ponta a ponta: entende o card, encomenda a exploração e o plano, **lê o plano** e
o leva à sua aprovação, dispara em paralelo o código, as Tasks e o roteiro de testes, leva os achados da revisão a você,
roda os passos manuais do teste com você e, com o seu OK, faz o commit, o push e abre a PR. Ele nunca lê código nem
usa o navegador: achar uma causa é trabalho do explorer, e o navegador é do qa.

**Explorer** — o leitor barato. Recebe perguntas numeradas ("onde fica a validação?", "qual o contrato do endpoint
X?") e responde com `arquivo:linha` ou com a consulta que prova: ids, enums, dado real pelo validador de SELECT do
contexto, chamada de API que só lê. Não desenha a solução nem altera nada. O relatório `exploration-<assunto>.md` é
reusado pelo plano. No **modo levantamento**, valida cada ponto do card e mapeia o fluxo de ponta a ponta. É também o agente por trás do
`/aidw ask`, `/aidw investigate`, `/aidw card`, `/aidw kb-review`, `/aidw refine` e `/aidw explain`.

**Researcher** — auxiliar opcional do explorer. Acionado só quando o código, as leituras de ambiente e a base de
conhecimento deixam lacunas abaixo de confiança alta (APIs externas, versões de bibliotecas/frameworks, comportamento de
runtime/SO, padrões/RFCs ou docs internas fora do repositório explorado). Pesquisa documentação interna, `Context7`,
sites oficiais, repositórios e issues no GitHub, artigos técnicos e vídeos (sem vazar segredos nem nomes privados de
contexto na busca externa), gravando `research-<assunto>.md` com fontes citadas. Nunca entra por padrão quando o explorer
já tem confiança alta.

**Planner** — escreve o `plan-<id>.md` (skill `to-spec`, pré-carregada): um plano **spec-driven, curto e
autossuficiente** — premissas verificadas, comportamento atual e desejado, os critérios de aceite e as regras de negócio
do card (`CA1`, `RN1`) e as **entregas** `E1`, `E2`… Cada entrega é o que um coder termina numa passada: os arquivos e o
que muda em cada um, os critérios que cobre, os testes de código que precisa, a doc do repositório que fica
desatualizada e o build. No **modo fix**, aplica os ajustes que você pediu. Se precisa de código que não conhece,
devolve `plan_needs_exploration`.

**Coder** — implementa **uma entrega por vez** no worktree, segue as convenções do projeto, roda só os comandos de build
e teste do plano, revisa o próprio diff e grava o patch. Num bloqueio de ambiente, reporta o comando e o erro exatos e
para. Nunca faz commit: o trabalho fica no worktree até a etapa PR. Testes de código só onde o ponta a ponta não
enxerga (um cálculo, um mapeamento, uma transição de estado…). **Ajuste de teste** (a pedido do qa): mudança temporária
marcada com `AIDW-TEST`, num patch só; a revisão e o commit nunca o veem.

**Reviewer** — revisa o **diff** de cada entrega contra o plano numa passada (skill `code-review`, pré-carregada):
qualidade (o guia do time e as convenções do repositório), **bugs** (cada um com o cenário de falha) e **segurança**
(cada falha com o caminho de ataque). Cada achado tem ID estável, severidade, categoria, a correção mínima, o código antes
e depois e a **recomendação** (manter ou descartar, e por quê). Quando o contexto tem um checklist de revisão, roda só
os itens cujo gatilho aparece no diff. Ao revisar a correção de um **escape** (um bug devolvido pela QA, um pedido de
mudança da revisão do time), também redige um *candidato ao checklist* para o `/aidw:done`. No **modo PR** (a PR de outra pessoa), cada achado que
vale contar ao autor vem com o rascunho do comentário; ele nunca comenta, aprova nem conclui a PR.

**QA** — dois momentos:
1. **Roteiro e massa** (modo `plan`, em paralelo com o coder): `test-script-<id>.md` com cada `CA`/`RN`, passos,
   resultado esperado, evidência e como provar (`auto-api`, `auto-browser`, `auto-suite` ou `manual`), e a massa,
   listando em *Approvals* o que precisa ser criado ou alterado.
2. **Teste** (modo `test`, depois da sua revisão de código): confere o roteiro contra o diff final, roda as escritas
   aprovadas e os passos automáticos e marca ✅/❌ com a evidência. Os passos manuais ficam para você e o orquestrador.
   Um passo de navegador que ele não consegue rodar porque nenhum navegador conecta vira `manual` com a nota
   `browser_unavailable`, para um qa novo rodá-lo assim que você conectar o navegador.

**Documenter** — depois da aprovação do plano, escreve o README da demanda (`readme-<id>.md`: o que o card entrega, em
palavras simples, sem o detalhe técnico do plano nem as suas decisões), anexa ao card quando o contexto pede e cria uma Task por
entrega; o
plano fica na pasta da demanda como a spec dos agentes. Depois dos testes, atualiza o README com o que foi feito e
testado e escreve o `pr-<id>.md` (mensagem de commit, título, descrição, work items, pendências para a QA). Quem faz o
commit, o push, abre a PR e troca o README no card é o orquestrador, com o seu OK. No modo **work item**
(`/aidw investigate`, `/aidw card`), redige uma User Story ou dívida técnica, criada só com o seu OK dos campos.

## Modelos e effort

O AiDW roteia **cada delegação dinamicamente** com `aidw.py route` antes de chamar o agente. Cada papel tem uma matriz
de complexidade, pisos opcionais, uma régua de famílias por provedor e um perfil local de execução.

| Papel | `light` (Leve) | `standard` (Padrão) | `complex` (Complexa) | Piso |
|---|---|---|---|---|
| `orchestrator` | modelo e effort do chat (nunca sobrescritos) | — | — | — |
| `explorer` | `fast` · medium | `fast` · medium | `mid` · high | — |
| `researcher` | `fast` · medium | `mid` · medium | `top` · high | — |
| `planner` | `mid` · high | `mid` · high | `top` · high | `mid` · high |
| `coder` | `mid` · medium | `mid` · high | `top` · medium | — |
| `reviewer` | `mid` · high | `mid` · high | `top` · high | `mid` · high (r1) |
| `reviewer` (fix / trivial) | `mid` · low | `mid` · medium | `mid` · medium | — |
| `qa` | `mid` · medium | `mid` · medium | `mid` · high | — |
| `documenter` | `fast` · medium | `fast` · medium | `fast` · medium | — |

### Como o `aidw.py route` decide

1. **Nível de complexidade (`light | standard | complex`):** calculado a partir do bloco estruturado `- Complexity:
   files=<N>, systems=<N>, signals=[...]` da entrega (escrito pelo `planner` no `plan-<id>.md`), tipo do card, SP do
   levantamento e rodada. Sinais de risco (`contract`, `migration`, `sql_write`, `concurrency`, `performance`, `auth`,
   `legacy_no_tests`) sobem o nível. O orquestrador pode subir **no máximo um nível** com `--raise-to` e um `--reason`
   nomeado, mas nunca reduzir nem baixar do piso.
2. **Perfil de execução e provedor:** lê `[execution] profile` e `providers` do `aidw.config.toml`:
   - `native`: usa o provedor do chat para todo papel.
   - `work`: principal **Claude** (`planner`, `coder`, `explorer`, `qa`), secundário **Gemini** (`reviewer`,
     `documenter`, `researcher`), e **Codex** só como fallback se Claude e Gemini falharem. Mantém aderência de provedor na re-revisão.
   - `personal`: **Codex** principal, **Gemini** (`reviewer`, `documenter`, `researcher`); **nunca seleciona Claude**.
   - `custom`: usa listas explícitas por papel em `[routing]` do `aidw.config.toml`.
3. **Régua de famílias (`config/models.toml` + `aidw.py models`):** resolve cada tier para a versão mais nova da família
   disponível no catálogo ao vivo (ou `t3-capabilities.json`). Famílias só de chat (`fable`, `astra`) **nunca** são
   escolhidas para agentes. O `aidw.py route` grava a decisão em `<demanda>/routes.json` (que o `aidw-mods` valida).

**O orquestrador roda com o modelo e o effort do chat em que é aberto — `[agents.orchestrator]` muda só a recomendação
mostrada na seção Runtime.**

### Onde ficam os padrões

| O quê | Onde |
|---|---|
| Matriz de complexidade (`light`/`standard`/`complex`), `floor` e `[rules]` | `[routing.matrix.<papel>]` no `orchestrator/config/routing.toml` |
| Padrão dos papéis (`enabled`, tier `model`, `effort`) | `DEFAULT_AGENTS` no `aidw.py` |
| Régua de famílias (`top`/`mid`/`fast`, `chat_only`) e catálogo | `[providers.<p>]` e `[models.*]` no `config/models.toml` |
| Perfil local, ajustes da régua e nomes dos agentes | `[execution]`, `[routing]`, `[models.<p>]`, `[agents.<papel>]` no `aidw.config.toml` |
| Sobreposições do time (regras e matriz de roteamento) | `contexts/<nome>/routing.toml` (mesclado sobre o arquivo do núcleo) |

`python aidw.py status --agents` lista os agentes base resolvidos, e `python aidw.py route --session` mostra a tabela de
roteamento da sessão atual (provedor, modelo, tier e método por papel).

### Trocar modelo e effort

**Pelo perfil (recomendado)** — defina `[execution]` no `aidw.config.toml` (`work`, `personal`, `native` ou `custom`),
rode `python aidw.py install` e abra um chat novo.

**Sobreposição por papel** — no `aidw.config.toml`, depois `python aidw.py install`:

```toml
[agents.coder]
model = "opus"            # chave do config/models.toml; sem ela, o `aidw.py route` escolhe pelo tier
effort = "medium"         # sobrescreve o effort padrão

[routing]
reviewer = ["gemini", "claude", "codex", "chat"]   # prioridade de provedor personalizada para um papel
```

**Quando um provedor lança família nova** — o `aidw.py models` avisa e mostra como associá-la em `[models.<p>]` dentro do
`aidw.config.toml` (`top = "<família>"`, `mid = ...`, `fast = ...`, ou `chat_only = [...]`).

**O orquestrador** — escolha o modelo e o effort no próprio chat (seletor do Claude Code ou `/model`).

**Numa tarefa** — peça ao orquestrador ("use Opus no coder neste ticket"). Ele passa `model` só naquela delegação
porque você pediu; a trava do `aidw-mods` confere no `routes.json` e recusa um `model` não pedido.

### Equivalência entre provedores

O `config/models.toml` usa o Claude como régua de referência e mapeia cada tier para as famílias equivalentes:

| Tier | Claude (`claude`) | Gemini (`gemini`) | Codex (`codex`) |
|---|---|---|---|
| `top` | `opus` | `carbon` | `sol` |
| `mid` | `sonnet` | `neon` | `terra` |
| `fast` | `haiku` | `hydrogen` | `luna` |
| `chat_only` (só orquestrador) | `fable` | — | `astra` |

No Claude, `model_id` é o apelido auto-resolvido (`opus`, `sonnet`, `haiku`). No Codex e no Gemini, o `aidw.py models`
escolhe a versão mais nova da família no `~/.codex/models_cache.json`, `~/.gemini/` ou `state/t3-capabilities.json`.

## Contrato de saída

Todo agente termina com **um** bloco JSON:

```json
{
  "state": "<um dos estados do agente>",
  "files_changed": [],
  "commands": ["<comandos exatos que rodou>"],
  "errors": [],
  "questions": [],
  "approvals": [],
  "notes": []
}
```

O `state` decide o próximo passo ([workflow.md](workflow.md#como-o-próximo-passo-é-escolhido)). `questions`: o que
bloqueia, com opções. `approvals`: ações travadas propostas (comando ou texto exato) para o orquestrador pedir o seu OK.

| Agente | Estados |
|---|---|
| explorer | `exploration_complete`, `environment_blocked` |
| researcher | `research_complete`, `environment_blocked` |
| planner | `plan_ready`, `plan_has_open_questions`, `plan_needs_exploration` |
| coder | `implementation_complete`, `implementation_failed`, `environment_blocked`, `implementation_has_open_questions`, `policy_requires_approval` |
| reviewer | `review_findings`, `review_approved`, `pr_review_done` (modo PR), `agent_wrote` (se um revisor só-leitura de outro provedor alterou algum arquivo) |
| qa | `test_plan_ready`, `test_plan_has_open_questions` (plan); `tests_passed`, `tests_failed`, `manual_test_required`, `test_adjustment_needed`, `environment_blocked`, `policy_requires_approval` (test) |
| documenter | `task_complete`, `pr_ready`, `environment_blocked`, `policy_requires_approval` |

## O que um agente recebe

O `install` monta a definição de cada agente em camadas:

1. `agents/<papel>/AGENT.md` do núcleo: ROLE, INPUT, PROCESS, OUTPUT e RULES.
2. As políticas do núcleo (`orchestrator/policies/`) e as do contexto (`contexts/<nome>/policies/`).
3. O que o contexto inclui para o papel (`[agents.<papel>] include`).
4. A lista de referências do papel (`reference`), com o momento de ler cada uma; o conteúdo **não** entra no prompt.
5. Os *Systems* do contexto: repositórios, stack, comandos de build e teste.
6. As skills do papel (núcleo e contexto); as de `preload` já vêm carregadas.
7. A regra de idioma: os relatórios saem no idioma do contexto.

Na delegação, o orquestrador passa só caminhos: o plano e a entrega, o relatório anterior, uma tarefa curta quando há.
Quanto menos um agente precisa procurar, menos ele gasta.

## Ligar e desligar agentes

```toml
[agents.qa]
enabled = false           # o orquestrador nunca delega a ele e faz a etapa ele mesmo, barato, ou pula
```

Com o explorer ou o planner desligados, o orquestrador faz a etapa ele mesmo. O orquestrador não pode ser desligado. Uma
config antiga com `[agents.api-db]`, `[agents.bug-hunter]` ou `[agents.security]` (papéis que saíram) é aceita com
aviso. Nomes que colidem com agentes do CLI (`plan`, `explore`, `default`, `general-purpose`…) são recusados.

## Criar um agente

1. `agents/<papel>/AGENT.md` com frontmatter `tools` e `description`, e as seções ROLE, INPUT, PROCESS, OUTPUT (com os
   valores de `state`) e RULES.
2. Os estados novos em `[rules]` do `orchestrator/config/routing.toml`.
3. O papel em `DEFAULT_AGENTS`, `DEFAULT_NAMES`, `DELEGATED_ROLES`, `PROFILE_PREFERENCES` e `RUN_PROFILE` no `aidw.py`.
4. A matriz de complexidade em `[routing.matrix.<papel>]` no `orchestrator/config/routing.toml`.
5. `[agents.<papel>]` no `aidw.config.example.toml` e, se fizer sentido, os MCPs no `config/mcp.toml`.
6. `python tests/run.py` e `python aidw.py install`.
